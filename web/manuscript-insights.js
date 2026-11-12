/* Manuscript insights: what the prose engine says about the writing.

   Three scopes: the open chapter, the book, and the whole series (every
   book in the world). All of them are measured in a worker, so a pause in
   the typing never costs the author a frame, and chapter results are cached
   by file and version, so a book re-measures only what changed.

   The side tab shows the headline numbers beside the prose; the full-width
   Insights view lays out every table and chart, with per-book columns for
   a series; Save report writes the tables beside the book's exports. The
   seven lenses (sentence rhythm, dialogue, overused words, dialogue tags,
   world names, passive voice, adverbs, parts of speech) are decorations the surface draws from this
   module's spans. */
(function attachAtlasManuscriptInsights(root, factory) {
  const isNode = typeof module === 'object' && module.exports;
  const prose = isNode ? require('./prose-analysis.js') : root.AtlasProseAnalysis;
  const charts = isNode ? require('./manuscript-charts.js') : root.AtlasManuscriptCharts;
  const text = isNode ? require('./manuscript-text.js') : root.AtlasManuscriptText;
  const api = factory(prose, charts, text);
  if (isNode) module.exports = api;
  if (root) root.AtlasManuscriptInsights = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function manuscriptInsightsModule(Prose, Charts, Text) {
  'use strict';
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps the device's own, as toLocaleString() wrote it.
  const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

  const { formatWords } = Text;
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  // Which lenses the author keeps on; a local preference (see
  // tests/test_app_settings.py STATE_OWNERSHIP).
  const LENS_KEY = 'cartovox.manuscriptLenses.v1';
  const LENSES = Object.freeze(['rhythm', 'dialogue', 'overused', 'tags', 'mentions', 'passive', 'adverbs', 'speech']);
  const SCOPES = Object.freeze(['chapter', 'book', 'series']);
  const CHAPTER_DEBOUNCE_MS = 500;
  const WATCH_LIMIT = 12;
  const WORKER_PATH = '/prose-analysis-worker.js';
  // The full word list shows this many rows at a time; Show more adds as many.
  const WORD_PAGE = 200;

  /* The book per point of view: every scene told from one viewpoint,
     merged and measured as one text. Scenes without a point of view are
     left out rather than guessed. */
  function viewpointRows(chapters) {
    const groups = new Map();
    for (const chapter of chapters || []) {
      for (const entry of chapter.viewpoints || []) {
        const key = entry.pov.toLocaleLowerCase();
        if (!groups.has(key)) groups.set(key, { pov: entry.pov, scenes: 0, results: [] });
        const group = groups.get(key);
        group.scenes += 1;
        group.results.push(entry.result);
      }
    }
    return [...groups.values()].map(group => {
      const summary = Prose.summarize(Prose.merge(group.results), { limit: 1 });
      return { pov: group.pov, scenes: group.scenes, words: summary.overview.words,
               dialogue: summary.dialogue.share, sentence: summary.overview.avgSentenceWords };
    }).sort((a, b) => b.words - a.words || a.pov.localeCompare(b.pov));
  }

  function create(ctx) {
    const { view, ids, hub, deps, el, listen, setHtml } = ctx;
    const trackWork = (task, options) => Helpers.trackWork(task, options);
    const { document, storage, escapeHtml, announceInteraction, schedule, cancel } = deps;

    const api = (...args) => hub.api(...args);
    const manuscriptUrl = (...args) => hub.manuscriptUrl(...args);
    const runCommand = (...args) => hub.runCommand(...args);
    const currentBook = (...args) => hub.currentBook(...args);
    const flush = (...args) => hub.flush(...args);
    const setReading = (...args) => hub.setReading(...args);
    const renderReadState = (...args) => hub.renderReadState(...args);
    const openChapter = (...args) => hub.openChapter(...args);
    const refreshLenses = (...args) => hub.refreshLenses?.(...args);
    const renderChecks = (...args) => hub.renderChecks(...args);
    const loadGazetteer = (...args) => hub.loadGazetteer(...args);
    const loadLinkTargets = (...args) => hub.loadLinkTargets(...args);

    view.insightsOpen = false;
    view.insightsScope = 'chapter';
    view.insightsBusy = false;
    view.insightsError = '';
    view.insightsStopWords = false;
    view.insightsIgnore = '';
    view.lenses = recallLenses();

    let chapterTimer = null;
    let chapterResult = null;
    let chapterText = null;
    let chapterFile = null;
    let chapterNamesKey = '';
    // The status bar's hover line, worked out once per measurement. It can
    // only change when chapterResult does, and the status bar is redrawn on
    // every keystroke.
    let chapterLine = '';
    let scopeData = null;
    let scopeSequence = 0;
    let chapterSequence = 0;
    let worker = null;
    let workerSequence = 0;
    let reportBusy = false;
    const pending = new Map();
    const cache = new Map();
    // The full word list's choices; the list redraws on its own as they change.
    const wordList = { query: '', sort: 'count', common: false, chapter: -1, shown: WORD_PAGE };

    // ------------------------------------------------------------------
    // Lens preferences
    // ------------------------------------------------------------------

    function recallLenses() {
      // World names are on until the author turns them off.
      const flags = { rhythm: false, dialogue: false, overused: false,
                      tags: false, mentions: true, passive: false, adverbs: false,
                      speech: false };
      if (!storage) return flags;
      try {
        const parsed = JSON.parse(storage.getItem(LENS_KEY) || '{}');
        for (const name of LENSES) if (parsed && typeof parsed[name] === 'boolean') flags[name] = parsed[name];
      } catch (error) { /* keep the defaults */ }
      return flags;
    }

    /* One expression matching every gazetteer name (longest first), so the
       surface can underline mentions; rebuilt when the gazetteer changes. */
    let mentionCache = { source: null, matcher: null };
    function mentionMatcher() {
      const gazetteer = view.gazetteer;
      if (!gazetteer) return null;
      if (mentionCache.source === gazetteer) return mentionCache.matcher;
      const kinds = new Map();
      for (const entry of gazetteer.entries || []) {
        const name = String(entry.name || '').trim();
        if (name.length < 3 || /^[a-z]/.test(name)) continue;
        if (!kinds.has(name)) kinds.set(name, entry.kind_label || entry.kind || 'Entry');
      }
      let matcher = null;
      if (kinds.size) {
        const alternatives = Array.from(kinds.keys()).sort((a, b) => b.length - a.length)
          .map(name => name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'));
        matcher = { re: new RegExp(`(?<![\\p{L}\\p{N}])(?:${alternatives.join('|')})(?![\\p{L}\\p{N}])`, 'gu'), kinds };
      }
      mentionCache = { source: gazetteer, matcher };
      return matcher;
    }

    function rememberLenses() {
      if (!storage) return;
      try { storage.setItem(LENS_KEY, JSON.stringify(view.lenses)); } catch (error) { /* ignore */ }
    }

    function setLens(name, on) {
      if (!LENSES.includes(name)) return;
      view.lenses[name] = Boolean(on);
      rememberLenses();
      renderLensMenu();
      refreshLenses();
    }

    function lensFlags() {
      return view.lenses;
    }

    /* The measurement a pane's lens reads. The pane being written in has
       the one the worker keeps current as the author types; the pane beside
       is measured here, once for each text it holds, so its lens marks its
       own chapter's reused words and follows its own quotation marks rather
       than the other chapter's. */
    let besideMeasure = { text: null, key: null, result: null };
    function lensMeasure(pane) {
      const active = !pane || !ctx.activePane || pane === ctx.activePane();
      // Just after the panes change places the worker's measurement is
      // still the other chapter's; until it catches up, measure here.
      if (active && (!chapterResult || chapterFile === view.chapter?.chapter)) return { result: chapterResult, text: view.text };
      const slot = active ? ctx.activePane?.()?.slot || view : pane.slot;
      const text = String(slot?.text || '');
      if (!slot?.chapter) return { result: null, text };
      const options = analysisOptions();
      if (besideMeasure.text !== text || besideMeasure.key !== options.key) {
        besideMeasure = { text, key: options.key, result: Prose.analyze(text, options) };
      }
      return { result: besideMeasure.result, text };
    }

    /* What the surface needs to draw over a pane (the active one when none
       is named): the words to flag as overused (that chapter's top reused
       families) and the dialogue style. */
    function lensContext(pane) {
      const watch = new Set();
      const { result, text } = lensMeasure(pane);
      if (view.lenses.overused && result) {
        const groups = Prose.lemmaGroups(result.vocab, { caps: result.caps, lower: result.lower, ignore: ignoreList() });
        for (const group of groups.slice(0, WATCH_LIMIT)) for (const form of Object.keys(group.forms)) watch.add(form);
      }
      let mentions = null;
      if (view.lenses.mentions) {
        mentions = mentionMatcher();
        if (!mentions && view.worldId && !view.gazetteer) loadGazetteer().then(() => refreshLenses());
      }
      return { watch, dialogue: lensDialogueStyle(result, text), mentions, adverbs: adverbLanguage() };
    }

    /* A capitalised name the world does not know becomes a character page. */
    async function createCharacter(name, fields = {}) {
      const clean = String(name || '').trim();
      if (!clean || !view.worldId) return null;
      const result = await runCommand({ action: 'create_character', name: clean, fields });
      if (!result?.character) return null;
      announceInteraction('completed', t('Character page made'), t('{name} now has a page under codex/characters and a dossier in the World panel.', { name: result.character.name }));
      hub.forgetLinkTargets?.();
      await Promise.all([loadLinkTargets(), loadGazetteer({ force: true })]);
      mentionCache = { source: null, matcher: null };
      refreshInsights();
      refreshLenses();
      return result.character;
    }

    /* The book may fix its quotation style; otherwise each chapter decides
       from its own marks and the lenses follow the open chapter. */
    function dialogueStyle() {
      const fixed = currentBook()?.style?.dialogue_quotes;
      return fixed === 'single' || fixed === 'double' ? fixed : 'auto';
    }

    /* The book's language for its adverbs (Prose.isAdverb), or '' when the
       lens has no pattern for it and is not offered. */
    function adverbLanguage() {
      const code = Text.bookLanguage(currentBook()?.style, globalThis.AtlasInterfaceLanguage?.language?.());
      return Prose.adverbLanguage(code);
    }

    function lensDialogueStyle(result = chapterResult, text = view.text) {
      const fixed = dialogueStyle();
      if (fixed !== 'auto') return fixed;
      return result?.dialogueStyle || Prose.detectDialogueStyle(text);
    }

    function ignoreList() {
      return String(view.insightsIgnore || '').split(/[,\s]+/).map(row => row.trim()).filter(Boolean);
    }

    function renderLensMenu() {
      const menu = el(ids.lensMenu);
      if (!menu || typeof menu.querySelectorAll !== 'function') return;
      let active = 0;
      const adverbs = adverbLanguage();
      menu.querySelectorAll('[data-lens]').forEach(input => {
        // A book in a language the Adverbs lens cannot read does not offer it.
        if (input.dataset.lens === 'adverbs') {
          const label = input.closest?.('label');
          if (label) {
            label.hidden = !adverbs;
            label.title = adverbs ? '' : t('The Adverbs lens reads books in English, German, French, Spanish and Portuguese');
          }
          if (!adverbs) return;
        }
        const on = Boolean(view.lenses[input.dataset.lens]);
        input.checked = on;
        if (on) active += 1;
      });
      const summary = menu.querySelector('summary');
      if (summary) summary.textContent = active ? t('Lenses · {count}', { count: active }) : t('Lenses');
      menu.classList?.toggle?.('active', active > 0);
    }

    // ------------------------------------------------------------------
    // Names the engine should count: every gazetteer entry and vault page
    // ------------------------------------------------------------------

    function worldNames() {
      const names = new Set();
      for (const entry of view.gazetteer?.entries || []) {
        const name = String(entry.name || '').trim();
        if (name.length > 2) names.add(name);
      }
      for (const row of view.linkTargets || []) {
        const title = String(row.title || '').trim();
        if (title.length > 2 && !/^(?:overview|index|readme)$/i.test(title) && row.kind !== 'novels') names.add(title);
      }
      return Array.from(names).sort();
    }

    /* A world of a few thousand named things rebuilds the same sorted list
       on every measurement; it only changes when the gazetteer or the vault
       listing does. */
    let optionsMemo = { gazetteer: null, targets: null, dialogue: null, language: null, options: null };

    function analysisOptions() {
      const dialogue = dialogueStyle();
      const language = adverbLanguage();
      if (optionsMemo.options && optionsMemo.gazetteer === view.gazetteer
          && optionsMemo.targets === view.linkTargets && optionsMemo.dialogue === dialogue
          && optionsMemo.language === language) {
        return optionsMemo.options;
      }
      const names = worldNames();
      // Characters, with their aliases, for telling who speaks.
      const speakers = (view.gazetteer?.entries || []).filter(entry => entry.kind === 'characters')
        .map(entry => [String(entry.name || ''), ...(entry.aliases || [])]).filter(row => row[0]);
      const options = { names, dialogue, speakers, language,
        key: JSON.stringify([dialogue, names, speakers, language]) };
      optionsMemo = { gazetteer: view.gazetteer, targets: view.linkTargets, dialogue, language, options };
      return options;
    }

    // ------------------------------------------------------------------
    // The open chapter, as the author types
    // ------------------------------------------------------------------

    function scheduleChapterInsights() {
      if (chapterTimer) cancel(chapterTimer);
      chapterTimer = schedule(() => {
        chapterTimer = null;
        return measureChapter();
      }, CHAPTER_DEBOUNCE_MS);
    }

    /* The open chapter, measured in the worker like the books are, so a
       pause in the typing never costs the author a frame. An answer that
       arrives after the author has moved on is dropped. */
    async function measureChapter() {
      if (!view.chapter) { chapterResult = null; chapterText = null; chapterLine = ''; return null; }
      const options = analysisOptions();
      const text = view.text;
      if (chapterText === text && chapterNamesKey === options.key && chapterResult) return chapterResult;
      const sequence = ++chapterSequence;
      const bookId = view.bookId;
      const file = view.chapter.chapter;
      let measured;
      try {
        measured = (await analyzeMany([{ key: 'chapter', markdown: text }], options)).chapter;
      } catch (error) {
        measured = Prose.analyze(text, options);
      }
      if (!measured || sequence !== chapterSequence
          || view.bookId !== bookId || view.chapter?.chapter !== file) return chapterResult;
      chapterResult = measured;
      chapterText = text;
      chapterFile = file;
      chapterNamesKey = options.key;
      measureStatusLine();
      hub.renderWords?.();
      // Summarising the chapter and laying out six sections of tables and
      // charts is only worth doing for someone who can see them; a closed
      // panel gets its numbers when it opens.
      if (view.insightsScope === 'chapter') {
        if (insightsShowing()) {
          scopeData = chapterScope(chapterResult);
          renderInsights();
          if (view.insightsOpen) renderInsightsView();
        } else {
          scopeData = null;
        }
      }
      if (view.lenses.overused) refreshLenses();
      return chapterResult;
    }

    /* Whether anything is on screen that draws from a measurement. */
    function insightsShowing() {
      return Boolean(view.insightsOpen || (view.sideOpen && view.sideTab === 'insights'));
    }

    /* One line for the status bar's hover: the chapter in numbers. */
    function chapterStatusLine() {
      return chapterLine;
    }

    function measureStatusLine() {
      if (!chapterResult) { chapterLine = ''; return; }
      const summary = Prose.summarize(chapterResult, { limit: 1 });
      const o = summary.overview;
      chapterLine = `${deviceNumber(o.chars)} characters · ${deviceNumber(o.sentences)} sentences · ${deviceNumber(o.paragraphs)} paragraphs · `
        + `${o.avgSentenceWords} words per sentence · ${o.avgWordChars} letters per word · ${summary.dialogue.share}% dialogue`
        + (summary.readability.measurable
          ? ` · reading ease ${summary.readability.ease} · ${summary.passive.share}% passive` : '');
    }

    function chapterScope(result) {
      const title = view.chapter?.title || 'Chapter';
      return {
        scope: 'chapter', title, summary: Prose.summarize(result, summaryOptions()), result,
        columns: [], chapters: [{ file: view.chapter?.chapter, title, result,
          book: view.bookId, bookTitle: currentBook()?.title, version: view.version, status: view.chapter?.status }],
      };
    }

    function summaryOptions() {
      return { limit: 40, includeStopWords: Boolean(view.insightsStopWords), ignore: ignoreList() };
    }

    // ------------------------------------------------------------------
    // Books and the series: fetched text, worker, cache
    // ------------------------------------------------------------------

    function getWorker() {
      if (worker !== null) return worker || null;
      const WorkerClass = typeof globalThis !== 'undefined' ? globalThis.Worker : null;
      if (typeof WorkerClass !== 'function') { worker = false; return null; }
      try {
        worker = new WorkerClass(WORKER_PATH);
        worker.onmessage = event => {
          const { id, results, error } = event.data || {};
          const job = pending.get(id);
          if (!job) return;
          pending.delete(id);
          if (error) job.reject(new Error(error));
          else job.resolve(results);
        };
        worker.onerror = () => {
          for (const job of pending.values()) job.reject(new Error(t('The analysis worker failed.')));
          pending.clear();
          try { worker.terminate(); } catch (error) { /* ignore */ }
          worker = false;
        };
      } catch (error) {
        worker = false;
      }
      return worker || null;
    }

    /* Measure many chapters, off the main thread when a worker exists. */
    function analyzeMany(chapters, options) {
      const instance = getWorker();
      if (!instance) {
        const results = {};
        for (const chapter of chapters) results[chapter.key] = Prose.analyze(chapter.markdown, options);
        return Promise.resolve(results);
      }
      const id = ++workerSequence;
      return new Promise((resolve, reject) => {
        pending.set(id, { resolve, reject });
        instance.postMessage({ id, chapters, options: { names: options.names, dialogue: options.dialogue, speakers: options.speakers,
                                                     language: options.language } });
      });
    }

    async function bookResults(book, options) {
      const worldId = view.worldId;
      const listing = await api(manuscriptUrl(worldId, '/text', { book: book.id }));
      if (!listing.ok || !Array.isArray(listing.body?.chapters)) {
        throw new Error(listing.body?.error || t('“{title}” could not be read.', { title: book.title }));
      }
      const rows = listing.body.chapters.map(row => {
        const open = view.worldId === worldId && view.bookId === book.id && view.chapter?.chapter === row.file;
        return { ...row, markdown: open ? view.text : row.markdown, version: open ? `open:${view.text.length}:${hash(view.text)}` : row.version };
      });
      const todo = [];
      // Scenes with a point of view are measured on their own as well, so the
      // book can be read per viewpoint; cached by chapter version like the rest.
      const viewpoints = row => (row.scenes || []).length
        ? Text.chapterScenes(row.markdown, row.scenes).filter(scene => scene.pov.trim())
        : [];
      for (const row of rows) {
        const key = `${worldId}/${book.id}/${row.file}`;
        const hit = cache.get(key);
        if (hit && hit.version === row.version && hit.options === options.key
            && hit.metadataVersion === listing.body.metadata_version) continue;
        todo.push({ key, markdown: row.markdown, version: row.version });
        for (const scene of viewpoints(row)) {
          todo.push({ key: `${key}#${scene.id}`, markdown: row.markdown.slice(scene.start, scene.end), version: row.version });
        }
      }
      if (todo.length) {
        const results = await analyzeMany(todo, options);
        for (const item of todo) {
          if (results[item.key]) cache.set(item.key, { version: item.version, options: options.key,
            metadataVersion: listing.body.metadata_version, result: results[item.key] });
        }
      }
      const measuredRows = rows.map(row => ({
        file: row.file, title: row.title, status: row.status,
        version: listing.body.chapters.find(source => source.file === row.file)?.version,
        result: cache.get(`${worldId}/${book.id}/${row.file}`)?.result || Prose.analyze('', options),
        viewpoints: viewpoints(row).map(scene => ({
          pov: scene.pov.trim(),
          result: cache.get(`${worldId}/${book.id}/${row.file}#${scene.id}`)?.result,
        })).filter(entry => entry.result),
      }));
      measuredRows.metadataVersion = listing.body.metadata_version;
      // A chapter whose file could not be read is named, not measured as empty.
      measuredRows.skipped = (listing.body.skipped || []).map(row => ({ title: row.title, bookTitle: book.title }));
      return measuredRows;
    }


    function hash(text) {
      let value = 0;
      for (let i = 0; i < text.length; i += 1) value = (value * 31 + text.charCodeAt(i)) >>> 0;
      return value.toString(36);
    }

    async function measureScope(scope) {
      const sequence = ++scopeSequence;
      if (scope === 'chapter') {
        const result = await measureChapter();
        if (sequence !== scopeSequence) return null;
        scopeData = result ? chapterScope(result) : null;
        renderInsights();
        if (view.insightsOpen) renderInsightsView();
        return scopeData;
      }
      const books = scope === 'book' ? [currentBook()].filter(Boolean) : (view.manuscript?.books || []);
      if (!books.length) { scopeData = null; return null; }
      view.insightsBusy = true;
      view.insightsError = '';
      renderInsights();
      if (view.insightsOpen) renderInsightsView();
      try {
        await Promise.all([loadGazetteer(), loadLinkTargets()]);
        const options = analysisOptions();
        const columns = [];
        const chapters = [];
        const skipped = [];
        for (const book of books) {
          const rows = await bookResults(book, options);
          if (sequence !== scopeSequence) return null;
          skipped.push(...rows.skipped);
          const result = Prose.merge(rows.map(row => row.result));
          columns.push({ id: book.id, title: book.title, result, metadataVersion: rows.metadataVersion,
            summary: Prose.summarize(result, summaryOptions()) });
          for (const row of rows) chapters.push({ ...row, book: book.id, bookTitle: book.title });
        }
        const result = Prose.merge(columns.map(column => column.result));
        scopeData = {
          scope, title: scope === 'book' ? books[0].title : t('All books'),
          summary: Prose.summarize(result, summaryOptions()), result,
          columns: scope === 'series' ? columns : [], chapters,
          viewpoints: viewpointRows(chapters),
          bookVersions: columns.map(column => ({ book: column.id, version: column.metadataVersion })),
          skipped,
        };
      } catch (error) {
        if (sequence !== scopeSequence) return null;
        view.insightsError = error.message || t('The book could not be measured.');
        scopeData = null;
      } finally {
        if (sequence === scopeSequence) view.insightsBusy = false;
      }
      renderInsights();
      if (view.insightsOpen) renderInsightsView();
      return scopeData;
    }

    function setScope(scope) {
      if (!SCOPES.includes(scope)) return;
      view.insightsScope = scope;
      measureScope(scope);
    }

    function refreshInsights() {
      // Re-summarise from cached results when only a display option changed.
      if (scopeData && view.insightsScope !== 'chapter') {
        scopeData.summary = Prose.summarize(scopeData.result, summaryOptions());
        for (const column of scopeData.columns) column.summary = Prose.summarize(column.result, summaryOptions());
        renderInsights();
        if (view.insightsOpen) renderInsightsView();
        return;
      }
      measureScope(view.insightsScope);
    }

    // ------------------------------------------------------------------
    // Rendering
    // ------------------------------------------------------------------

    function num(value, digits = 0) {
      return deviceNumber(Number(value || 0), { maximumFractionDigits: digits });
    }

    function tile(label, value, detail = '') {
      return `<div class="ms-stat"><span class="ms-stat-value">${escapeHtml(value)}</span><span class="ms-stat-label">${escapeHtml(label)}</span>${detail ? `<span class="ms-stat-detail">${escapeHtml(detail)}</span>` : ''}</div>`;
    }

    /* Cells are text, never markup: a row that wants an aside beside its
       label passes `{ text, note }` and both halves are escaped here. Rows
       used to smuggle an <em> into the string instead, and every one of its
       angle brackets was shown to the reader. */
    function cellValue(cell) {
      return cell && typeof cell === 'object' ? cell.text : cell;
    }

    function cellHtml(cell) {
      const value = cellValue(cell);
      const text = escapeHtml(typeof value === 'number' ? num(value, 2) : value);
      const note = cell && typeof cell === 'object' ? cell.note : '';
      return note ? `${text} <em class="ms-cell-note">${escapeHtml(note)}</em>` : text;
    }

    function table(head, rows, { className = '' } = {}) {
      if (!rows.length) return '<p class="ms-insights-empty" data-i18n="Nothing to show yet.">Nothing to show yet.</p>';
      // A column is numeric when every cell in it reads as a number.
      const numeric = head.map((_, index) => index > 0 && rows.every(row => typeof cellValue(row[index]) === 'number' || /^[\d.,\s%]+$/.test(String(cellValue(row[index]) ?? ''))));
      const cls = index => (numeric[index] ? ' class="num"' : '');
      return `<table class="ms-table ${className}"><thead><tr>${head.map((cell, index) => `<th${cls(index)}>${escapeHtml(cell)}</th>`).join('')}</tr></thead><tbody>`
        + rows.map(row => `<tr>${row.map((cell, index) => `<td${cls(index)}>${cellHtml(cell)}</td>`).join('')}</tr>`).join('')
        + '</tbody></table>';
    }

    // The first measured column: this chapter, this book or this series.
    function thisScope(scope) {
      return scope === 'chapter' ? t('This chapter') : scope === 'book' ? t('This book') : scope === 'series' ? t('This series') : `This ${scope}`;
    }

    function columnHeads(data) {
      return (data.columns || []).map(column => column.title);
    }

    function wordColumnCount(word, column) {
      return Object.keys(word.forms).reduce((sum, form) => sum + (column.result.vocab[form] || 0), 0);
    }

    function nameColumnCount(name, column) {
      return column.result.names[name] ?? column.result.vocab[name] ?? 0;
    }

    function overviewHtml(data, compact) {
      const o = data.summary.overview;
      const tiles = [
        tile(t('words'), num(o.words), o.suggestedWords ? (globalThis.AtlasInterfaceLanguage?.t?.('{count} suggested', { count: num(o.suggestedWords) })
          ?? `${num(o.suggestedWords)} suggested`) : ''),
        tile(t('sentences'), num(o.sentences)),
        tile(t('paragraphs'), num(o.paragraphs)),
        tile(t('words per sentence'), num(o.avgSentenceWords, 1), t('median {value}', { value: num(o.medianSentenceWords) })),
        tile(t('letters per word'), num(o.avgWordChars, 2)),
        tile(t('dialogue'), `${num(o.dialogueShare, 1)}%`),
      ];
      const read = data.summary.readability;
      const passive = data.summary.passive;
      if (read.measurable) {
        tiles.push(tile(t('reading ease'), num(read.ease, 1), read.easeBand.toLowerCase()));
        tiles.push(tile(t('passive voice'), `${num(passive.share, 1)}%`,
          t('{count} of {total} sentences', { count: num(passive.sentences), total: num(o.sentences) })));
      }
      if (!compact) {
        tiles.push(tile(t('characters'), num(o.chars), t('{count} without spaces', { count: num(o.charsNoSpace) })));
        tiles.push(tile(t('sentences per paragraph'), num(o.avgParagraphSentences, 2), t('{count} words', { count: num(o.avgParagraphWords, 1) })));
        tiles.push(tile(t('pages'), num(o.pages, 1), t('{count} min to read', { count: num(o.readingMinutes) })));
      }
      const longest = o.longest && o.longest.words
        ? `<p class="ms-insights-note">${escapeHtml(t('Longest sentence: {count} words', { count: num(o.longest.words) }))}${compact ? '' : ` — <q${/^[\s"'“‘«„‚]/u.test(o.longest.text) ? ' class="ms-own-quotes"' : ''}>${escapeHtml(o.longest.text)}</q>`}</p>` : '';
      return `<div class="ms-stats${compact ? ' compact' : ''}">${tiles.join('')}</div>${longest}`;
    }

    /* Readability and voice. Three scores rather than one, because two of
       them read an estimated syllable count and the third reads letters: a
       wide gap between the grades is the estimate struggling, usually on
       invented names, and an author should be able to see that rather than
       trust one number. */
    function readabilityHtml(data, compact) {
      const read = data.summary.readability;
      const passive = data.summary.passive;
      if (!read.measurable) {
        return '<p class="ms-insights-note" data-i18n="Nothing to measure yet.">Nothing to measure yet.</p>';
      }
      const heads = (data.columns || []).map(column => column.title);
      const col = pick => (data.columns || []).map(column => pick(column.summary));
      const scores = table([t('Measure'), thisScope(data.scope), ...heads], [
        [{ text: t('Flesch Reading Ease'), note: `${read.easeBand} — ${read.easeNote}` },
          num(read.ease, 1), ...col(s => num(s.readability.ease, 1))],
        [t('Flesch–Kincaid Grade'), num(read.grade, 1), ...col(s => num(s.readability.grade, 1))],
        [t('Automated Readability Index'), num(read.ari, 1), ...col(s => num(s.readability.ari, 1))],
        [t('Words per sentence'), num(read.wordsPerSentence, 1), ...col(s => num(s.readability.wordsPerSentence, 1))],
        [t('Syllables per word'), num(read.syllablesPerWord, 2), ...col(s => num(s.readability.syllablesPerWord, 2))],
        [t('Letters per word'), num(read.lettersPerWord, 2), ...col(s => num(s.readability.lettersPerWord, 2))],
        [t('Words of three syllables or more'), `${num(read.longWordShare, 1)}%`, ...col(s => `${num(s.readability.longWordShare, 1)}%`)],
      ]);
      const voice = table([t('Passive voice'), thisScope(data.scope), ...heads], [
        [t('Sentences carrying one'), `${num(passive.sentences)} · ${num(passive.share, 1)}%`,
          ...col(s => `${num(s.passive.share, 1)}%`)],
        [t('Constructions'), num(passive.hits), ...col(s => num(s.passive.hits))],
        [t('Per 1,000 words'), num(passive.per1000, 1), ...col(s => num(s.passive.per1000, 1))],
        [t('Naming who acted'), num(passive.agents), ...col(s => num(s.passive.agents))],
        [t('Not naming who acted'), t('{count} · {share}% of them', { count: num(passive.agentless), share: num(passive.agentlessShare, 1) }),
          ...col(s => num(s.passive.agentless))],
      ]);
      const forms = passive.rows.length && !compact
        ? `<h4 data-i18n="Most used constructions">Most used constructions</h4>${table([t('Construction'), t('Count')],
          passive.rows.map(row => [row.key, row.count]))}` : '';
      let chapters = '';
      if (!compact && (data.chapters || []).length > 1) {
        const rows = data.chapters.map(row => {
          const s = Prose.summarize(row.result, { limit: 1 });
          return { title: row.title, ease: s.readability.ease,
                   band: s.readability.easeBand, grade: s.readability.grade,
                   passive: s.passive.share, measurable: s.readability.measurable };
        }).filter(row => row.measurable);
        if (rows.length) {
          chapters = `<h4 data-i18n="Chapter by chapter">Chapter by chapter</h4>${table(
            [t('Chapter'), t('Reading ease'), t('Band'), t('Grade'), t('Passive')],
            rows.map(row => [row.title, num(row.ease, 1), row.band,
              num(row.grade, 1), `${num(row.passive, 1)}%`]))}`;
        }
      }
      const caveat = '<p class="ms-insights-note" data-hint data-i18n="Flesch scores estimate syllables; passive voice is found by rule, so treat both as close.">Flesch scores estimate syllables; passive voice is found by rule, so treat both as close.</p>';
      return `${scores}${voice}${forms}${chapters}${caveat}`;
    }

    function sentencesHtml(data, compact) {
      const rows = data.summary.tiers.map(tier => ({ label: tier.label, value: tier.count, share: tier.share }));
      const chart = Charts.columns({ rows, width: compact ? 300 : 620, height: compact ? 150 : 240, title: compact ? '' : t('Sentence length distribution'), id: `ms-tiers-${data.scope}` });
      const heads = columnHeads(data);
      const body = data.summary.tiers.map((tier, index) => [tier.label, tier.count, `${num(tier.share, 2)}%`,
        ...(data.columns || []).map(column => `${num(column.summary.tiers[index].share, 2)}%`)]);
      let multiples = '';
      if (!compact && (data.chapters || []).length > 1) {
        multiples = `<h4 data-i18n="By chapter">By chapter</h4><div class="ms-chart-strip">${Charts.smallMultiples({
          items: data.chapters.map(row => ({ label: row.title, values: row.result.tiers })),
          tiers: Prose.TIERS.map(tier => tier.label),
        })}</div>`;
      }
      return `${chart}${table([t('Tier'), t('Sentences'), t('% of all'), ...heads], body)}${multiples}`;
    }

    function wordsHtml(data, compact) {
      const limit = compact ? 12 : 40;
      const heads = columnHeads(data);
      const rows = data.summary.reused.slice(0, limit).map((row, index) => [index + 1, row.label, row.count, num(row.per1000, 1),
        ...(data.columns || []).map(column => wordColumnCount(row, column))]);
      const controls = compact ? '' : `<div class="ms-insights-controls">
        <label data-i18n="Show grammatical words"><input type="checkbox" id="manuscript-insights-stop"${view.insightsStopWords ? ' checked' : ''}> Show grammatical words</label>
        <label data-i18n="Ignore">Ignore <input type="text" id="manuscript-insights-ignore" value="${escapeHtml(view.insightsIgnore)}" placeholder="words to leave out, comma separated" data-i18n-attrs="placeholder"></label>
      </div>`;
      return `${controls}${table(['#', t('Word (forms)'), t('Total'), t('Per 1,000'), ...heads], rows)}`;
    }

    /* The full word list (Prose.wordUsage): every word the scope uses,
       found, sorted and narrowed to a chapter, with each word's spread
       over the chapters as small bars. Its rows redraw on their own
       (renderWordList), so typing in Find keeps its caret. */
    function wordListControls(data) {
      const chapters = data.chapters || [];
      const options = chapters.length > 1 ? `<label><span>${escapeHtml(t('Count in'))}</span> <select id="manuscript-words-chapter">
          <option value="-1">${escapeHtml(t('Every chapter'))}</option>
          ${chapters.map((chapter, index) => `<option value="${index}"${wordList.chapter === index ? ' selected' : ''}>${escapeHtml(chapter.title || chapter.file || '')}</option>`).join('')}
        </select></label>` : '';
      const sorts = [['count', t('Most used')], ['rare', t('Least used')], ['alpha', t('A to Z')], ['spread', t('In most chapters')]];
      return `<div class="ms-insights-controls ms-word-controls">
          <label><span>${escapeHtml(t('Find'))}</span> <input type="search" id="manuscript-words-find" value="${escapeHtml(wordList.query)}" placeholder="${escapeHtml(t('letters in the word'))}"></label>
          <label><span>${escapeHtml(t('Sort'))}</span> <select id="manuscript-words-sort">${sorts.map(([id, label]) => `<option value="${id}"${wordList.sort === id ? ' selected' : ''}>${escapeHtml(label)}</option>`).join('')}</select></label>
          ${options}
          <label><input type="checkbox" id="manuscript-words-common"${wordList.common ? '' : ' checked'}> ${escapeHtml(t('Leave out common words'))}</label>
          <button type="button" class="btn btn-ghost btn-sm" id="manuscript-words-csv">${escapeHtml(t('Export CSV'))}</button>
        </div>
        <div id="manuscript-words-list" class="ms-word-list"></div>`;
    }

    function wordUsageFor(data) {
      const chapter = wordList.chapter < (data.chapters || []).length ? wordList.chapter : -1;
      return Prose.wordUsage(data.chapters || [], { common: wordList.common, ignore: ignoreList(),
        query: wordList.query, sort: wordList.sort, chapter });
    }

    function spreadSvg(row) {
      const most = Math.max(1, ...row.counts);
      const bars = row.counts.map((count, index) => {
        if (!count) return '';
        const height = Math.max(1, Math.round(count / most * 12));
        return `<rect x="${index * 3}" y="${12 - height}" width="2" height="${height}"></rect>`;
      }).join('');
      return `<svg class="ms-word-spread" viewBox="0 0 ${row.counts.length * 3} 12" width="${Math.min(240, row.counts.length * 3)}" height="12" aria-hidden="true">${bars}</svg>`;
    }

    function renderWordList() {
      const box = el('manuscript-words-list');
      const data = scopeData && scopeData.scope === view.insightsScope ? scopeData : null;
      if (!box || !data) return;
      const usage = wordUsageFor(data);
      const many = (data.chapters || []).length > 1 && wordList.chapter < 0;
      const shown = usage.rows.slice(0, wordList.shown);
      const head = ['#', t('Word as written'), t('Times used'), t('Per 1,000'), ...(many ? [t('Chapters'), t('Across the chapters')] : [])];
      const rows = shown.map((row, index) => `<tr><td class="num">${index + 1}</td><td>${escapeHtml(row.word)}</td>
          <td class="num">${num(row.total)}</td><td class="num">${num(row.per1000, 1)}</td>${many
        ? `<td class="num">${row.chapters}</td><td title="${escapeHtml(row.counts.join(' · '))}">${spreadSvg(row)}</td>` : ''}</tr>`).join('');
      const note = t('{distinct} different words; {shown} of {count} listed', {
        distinct: num(usage.distinct), shown: num(shown.length), count: num(usage.rows.length) });
      const tableHtml = rows
        ? `<table class="ms-table ms-word-table"><thead><tr>${head.map(cell => `<th>${escapeHtml(cell)}</th>`).join('')}</tr></thead><tbody>${rows}</tbody></table>`
        : `<p class="ms-insights-empty">${escapeHtml(t('No word matches.'))}</p>`;
      const more = usage.rows.length > shown.length
        ? `<button type="button" class="btn btn-ghost btn-sm" data-words-more>${escapeHtml(t('Show more'))}</button>` : '';
      setHtml(box, `<p class="side-note">${escapeHtml(note)}</p>${tableHtml}${more}`);
    }

    function exportWordList() {
      const data = scopeData && scopeData.scope === view.insightsScope ? scopeData : null;
      if (!data) return false;
      const usage = wordUsageFor(data);
      const titles = (data.chapters || []).map(chapter => chapter.title || chapter.file || '');
      const blob = new globalThis.Blob([Prose.csv(Prose.wordUsageRows(usage, titles))], { type: 'text/csv' });
      Helpers.saveBlob(blob, `${Helpers.safeFilename(t('{title} words', { title: data.title }))}.csv`, { document });
      return true;
    }

    function setWordList(key, value) {
      wordList[key] = value;
      wordList.shown = WORD_PAGE;
      renderWordList();
    }

    function dialogueHtml(data, compact) {
      const d = data.summary.dialogue;
      const tiles = [
        tile(t('dialogue share'), `${num(d.share, 1)}%`, t('{count} of {total} words', { count: num(d.words), total: num(d.words + d.narrativeWords) })),
        tile(t('lines of dialogue'), num(d.lines), t('{count} words each', { count: num(d.avgLineWords, 1) })),
        tile(t('lines with a tag'), `${num(d.taggedShare, 1)}%`, t('{count} with a beat or none', { count: num(d.beats) })),
      ];
      if (!compact) {
        tiles.push(tile(t('longest line'), t('{count} words', { count: num(d.longestLineWords) })));
        tiles.push(tile(t('longest run'), t('{count} paragraphs', { count: num(d.longestRun) }), t('of consecutive dialogue')));
      }
      let chapters = '';
      if (!compact && (data.chapters || []).length > 1) {
        const rows = data.chapters.map(row => {
          const s = Prose.summarize(row.result, { limit: 1 });
          return { title: row.title, share: s.dialogue.share, words: row.result.words };
        }).sort((a, b) => b.share - a.share);
        chapters = `<h4 data-i18n="Chapters by dialogue share">Chapters by dialogue share</h4>${table([t('Chapter'), t('Dialogue'), t('Words')], rows.map(row => [row.title, `${num(row.share, 1)}%`, row.words]))}`;
      }
      let viewpoints = '';
      if (!compact && (data.viewpoints || []).length) {
        const total = data.viewpoints.reduce((sum, row) => sum + row.words, 0) || 1;
        viewpoints = `<h4 data-i18n="By point of view">By point of view</h4>${table([t('Point of view'), t('Scenes'), t('Words'), t('Share'), t('Dialogue'), t('Words a sentence')],
          data.viewpoints.map(row => [row.pov, row.scenes, row.words, `${num(row.words / total * 100, 1)}%`,
            `${num(row.dialogue, 1)}%`, num(row.sentence, 1)]))}
          <p class="ms-insights-note" data-hint data-i18n="Only scenes with a point of view set in Plan.">Only scenes with a point of view set in Plan.</p>`;
      }
      let speakers = '';
      if (!compact && (data.summary.speakers || []).length) {
        speakers = `<h4 data-i18n="By speaker">By speaker</h4>${table([t('Speaker'), t('Lines'), t('Words'), t('Share of dialogue')],
          data.summary.speakers.map(row => [row.name, row.lines, row.words, `${num(row.share, 1)}%`]))}
          <p class="ms-insights-note">${escapeHtml(t('{share}% of the dialogue has a named speaker.', { share: num(d.attributedShare, 1) }))}</p>`;
      }
      return `<div class="ms-stats${compact ? ' compact' : ''}">${tiles.join('')}</div>${speakers}${viewpoints}${chapters}`;
    }

    function tagsHtml(data, compact) {
      const limit = compact ? 10 : 40;
      const heads = columnHeads(data);
      const rows = data.summary.tags.slice(0, limit);
      const chart = compact ? '' : Charts.ranked({
        rows: rows.slice(0, 30).map(row => ({ label: row.tag, value: row.count, share: row.share })),
        width: 620, title: t('Dialogue tag frequency'), id: `ms-tags-${data.scope}`,
      });
      const body = rows.map((row, index) => [index + 1, row.tag, row.count, `${num(row.share, 2)}%`,
        ...(data.columns || []).map(column => column.result.tags[row.tag] || 0)]);
      let extras = '';
      if (!compact) {
        if (data.summary.tagAdverbs.length) extras += `<h4 data-i18n="Tags with adverbs">Tags with adverbs</h4>${table([t('Tag'), t('Count')], data.summary.tagAdverbs.map(row => [row.key, row.count]))}`;
        if (data.summary.candidates.length) extras += `<h4 data-i18n="Possible tags the list does not know">Possible tags the list does not know</h4>${table([t('Word'), t('Count')], data.summary.candidates.map(row => [row.key, row.count]))}`;
      }
      return `<p class="ms-insights-note">${escapeHtml(t('{count} tags on {lines} lines of dialogue.', { count: num(data.summary.tagTotal), lines: num(data.summary.dialogue.lines) }))}</p>${chart}${table(['#', t('Dialogue tag'), t('Total'), t('% of tags'), ...heads], body)}${extras}`;
    }

    function namesHtml(data, compact) {
      const limit = compact ? 10 : 40;
      const heads = columnHeads(data);
      const named = data.summary.names.slice(0, limit).map(row => [row.key, row.count,
        ...(data.columns || []).map(column => nameColumnCount(row.key, column))]);
      const unknown = data.summary.properNouns.filter(row => !data.summary.names.some(name => name.key.toLowerCase() === row.key)).slice(0, limit);
      const others = unknown.map(row => [row.key, row.count, ...(data.columns || []).map(column => nameColumnCount(row.key, column))]);
      const actions = compact || !unknown.length ? '' : `<div class="ms-insights-controls ms-character-actions">${unknown.slice(0, 20).map(row =>
        `<button type="button" class="btn btn-ghost btn-sm" data-create-character="${escapeHtml(row.key)}" title="Make a character page so the world knows this name" data-i18n-attrs="title">＋ ${escapeHtml(row.key)}</button>`).join('')}</div>`;
      return `<h4 data-i18n="World names">World names</h4>${table([t('Name'), t('Mentions'), ...heads], named)}`
        + (others.length ? `<h4 data-i18n="Other capitalised names">Other capitalised names</h4>${table([t('Name'), t('Mentions'), ...heads], others)}${actions}` : '');
    }

    function extrasHtml(data) {
      const s = data.summary;
      return `<div class="ms-insights-grid">
        <section><h4 data-i18n="Repeated phrases">Repeated phrases</h4>${table([t('Phrase'), t('Count')], s.phrases.map(row => [row.key, row.count]))}</section>
        ${adverbLanguage()
          ? `<section><h4>${escapeHtml(t('Adverbs · {count} per 1,000 words', { count: num(s.adverbs.per1000, 1) }))}</h4>${table([t('Adverb'), t('Count')], s.adverbs.rows.map(row => [row.key, row.count]))}</section>`
          : `<section><h4 data-i18n="Adverbs">Adverbs</h4><p class="ms-insights-note">${escapeHtml(t('Adverbs are counted in books written in English, German, French, Spanish and Portuguese.'))}</p></section>`}
        <section><h4 data-i18n="Filter words">Filter words</h4>${table([t('Word'), t('Count'), t('Per 1,000')], s.filters.map(row => [row.key, row.count, num(row.per1000, 1)]))}</section>
        <section><h4 data-i18n="Sentence openers">Sentence openers</h4>${table([t('First word'), t('Sentences'), t('% of sentences')], s.openers.map(row => [row.key, row.count, `${num(row.share, 1)}%`]))}</section>
      </div>`;
    }

    function scopeButtons(active) {
      return SCOPES.map(scope => `<button type="button" class="btn btn-ghost btn-sm${scope === active ? ' active' : ''}" data-insights-scope="${scope}" aria-pressed="${scope === active}">${escapeHtml(scope === 'chapter' ? t('Chapter') : scope === 'book' ? t('Book') : t('Series'))}</button>`).join('');
    }

    function statusHtml() {
      if (view.insightsBusy) return '<p class="ms-insights-note" data-i18n="Measuring…">Measuring…</p>';
      if (view.insightsError) return `<p class="ms-insights-note is-error">${escapeHtml(view.insightsError)}</p>`;
      return '';
    }

    function skippedHtml(data) {
      if (!data.skipped?.length) return '';
      const names = data.skipped.map(row => data.scope === 'series' ? `“${row.title}” (${row.bookTitle})` : `“${row.title}”`);
      return `<p class="ms-insights-note is-error">${escapeHtml(data.skipped.length === 1
        ? t('Not measured: {names}. Its chapter file is missing or unreadable.', { names: names.join(', ') })
        : t('Not measured: {names}. Their chapter files are missing or unreadable.', { names: names.join(', ') }))}</p>`;
    }

    /* The side tab: headline numbers and the short tables. */
    function renderInsights() {
      const scopeBox = el(ids.insightsScope);
      if (scopeBox) setHtml(scopeBox, scopeButtons(view.insightsScope));
      const body = el(ids.insightsBody);
      if (!body) return;
      if (!view.chapter && view.insightsScope === 'chapter') {
        setHtml(body, '<p class="ms-insights-empty" data-i18n="Open a chapter, or choose Book or Series.">Open a chapter, or choose Book or Series.</p>');
        return;
      }
      const data = scopeData && scopeData.scope === view.insightsScope ? scopeData : null;
      if (!data) {
        setHtml(body, statusHtml() || '<p class="ms-insights-empty" data-i18n="Nothing measured yet.">Nothing measured yet.</p>');
        if (!view.insightsBusy && !view.insightsError) measureScope(view.insightsScope);
        return;
      }
      setHtml(body, statusHtml() + skippedHtml(data) + [
        `<section class="ms-insights-section"><h4>${escapeHtml(data.title)}</h4>${overviewHtml(data, true)}</section>`,
        `<section class="ms-insights-section"><h4 data-i18n="Sentence length">Sentence length</h4>${sentencesHtml(data, true)}</section>`,
        `<section class="ms-insights-section"><h4 data-i18n="Most reused words">Most reused words</h4>${wordsHtml(data, true)}</section>`,
        `<section class="ms-insights-section"><h4 data-i18n="Dialogue">Dialogue</h4>${dialogueHtml(data, true)}</section>`,
        `<section class="ms-insights-section"><h4 data-i18n="Dialogue tags">Dialogue tags</h4>${tagsHtml(data, true)}</section>`,
        `<section class="ms-insights-section"><h4 data-i18n="Names">Names</h4>${namesHtml(data, true)}</section>`,
        `<p class="ms-insights-more"><button type="button" class="btn btn-ghost btn-sm" data-insights-open data-i18n="Open the full Insights view">Open the full Insights view</button></p>`,
      ].join(''));
    }

    function renderInsightsState() {
      const box = el(ids.insights);
      const toggle = el(ids.insightsToggle);
      if (box) box.classList?.toggle?.('hidden', !view.insightsOpen);
      el(ids.main)?.classList?.toggle?.('ms-insights-open', view.insightsOpen);
      if (toggle) {
        toggle.setAttribute?.('aria-pressed', view.insightsOpen ? 'true' : 'false');
        toggle.classList?.toggle?.('active', view.insightsOpen);
        toggle.disabled = !view.manuscript?.books?.length;
      }
      renderReadState();
    }

    /* The full-width view: every section with the large charts. */
    function renderInsightsView() {
      const body = el(ids.insightsBody2);
      const info = el(ids.insightsInfo);
      const scopeBox = el(ids.insightsScope2);
      const save = el(ids.insightsSave);
      const xlsx = el(ids.insightsXlsx);
      if (scopeBox) setHtml(scopeBox, scopeButtons(view.insightsScope));
      const data = scopeData && scopeData.scope === view.insightsScope ? scopeData : null;
      if (save) save.disabled = !data || view.insightsBusy || reportBusy;
      if (xlsx) xlsx.disabled = !data || view.insightsBusy || reportBusy;
      if (info) {
        info.textContent = view.insightsBusy ? t('Measuring…') : view.insightsError ? view.insightsError
          : data ? `${data.title} · ${formatWords(data.summary.overview.words)} · ${t('{count} sentences', { count: num(data.summary.overview.sentences) })}`
            : '';
      }
      if (!body) return;
      if (!data) {
        setHtml(body, statusHtml() || '<p class="ms-insights-empty" data-i18n="Nothing measured yet.">Nothing measured yet.</p>');
        if (!view.insightsBusy && !view.insightsError) measureScope(view.insightsScope);
        return;
      }
      setHtml(body, skippedHtml(data) + [
        `<section class="ms-insights-section"><h3 data-i18n="Overview">Overview</h3>${overviewHtml(data, false)}</section>`,
        `<section class="ms-insights-section"><h3 data-i18n="Readability &amp; voice">Readability &amp; voice</h3>${readabilityHtml(data, false)}</section>`,
        `<section class="ms-insights-section"><h3 data-i18n="Sentence length">Sentence length</h3>${sentencesHtml(data, false)}</section>`,
        `<section class="ms-insights-section"><h3 data-i18n="Most reused words">Most reused words</h3>${wordsHtml(data, false)}</section>`,
        `<section class="ms-insights-section" id="manuscript-words"><h3>${escapeHtml(t('Every word'))}</h3>${wordListControls(data)}</section>`,
        `<section class="ms-insights-section"><h3 data-i18n="Dialogue">Dialogue</h3>${dialogueHtml(data, false)}</section>`,
        `<section class="ms-insights-section"><h3 data-i18n="Dialogue tags">Dialogue tags</h3>${tagsHtml(data, false)}</section>`,
        `<section class="ms-insights-section"><h3 data-i18n="Names">Names</h3>${namesHtml(data, false)}</section>`,
        `<section class="ms-insights-section"><h3 data-i18n="Habits">Habits</h3>${extrasHtml(data)}</section>`,
      ].join(''));
      renderWordList();
    }

    async function setInsightsOpen(flag) {
      if (flag && !await flush()) return false;
      if (flag && view.reading) await setReading(false);
      if (flag && view.outlineOpen) { view.outlineOpen = false; hub.renderOutlineState?.(); }
      if (flag && view.diffOpen) { view.diffOpen = false; hub.renderDiffState?.(); }
      view.insightsOpen = Boolean(flag);
      renderInsightsState();
      if (view.insightsOpen) {
        renderInsightsView();
        if (!scopeData || scopeData.scope !== view.insightsScope) measureScope(view.insightsScope);
      }
      return true;
    }

    // ------------------------------------------------------------------
    // Report
    // ------------------------------------------------------------------

    function reportFiles(data) {
      const tables = Prose.reportTables(data.summary, data.columns || []);
      const columns = data.columns || [];
      // A per-book ranked list is truncated. Read the measured maps for
      // this scope's selected rows so a lower-ranked occurrence stays real.
      data.summary.reused.forEach((word, index) => {
        columns.forEach((column, c) => {
          tables['03 reused words'][index + 1][c + 5] = wordColumnCount(word, column);
        });
      });
      data.summary.tags.forEach((tag, index) => {
        columns.forEach((column, c) => { tables['05 dialogue tags'][index + 1][c + 4] = column.result.tags[tag.tag] || 0; });
      });
      for (const row of tables['06 names'].slice(1)) {
        columns.forEach((column, c) => { row[c + 2] = nameColumnCount(row[0], column); });
      }
      tables['01 corpus metrics'] = [['Metric', 'Value', ...columns.map(column => column.title)],
        ...Object.entries(data.summary.overview).filter(([key]) => key !== 'longest')
          .map(([key, value]) => [key, value, ...columns.map(column => column.summary.overview[key])])];
      // The engine uses zero placeholders for unmeasurable readability;
      // report those explicitly so a blank chapter does not imply grade 0.
      for (const row of tables['11 readability'].slice(1)) {
        if (!data.summary.readability.measurable) row[1] = 'Unavailable (no prose sentences)';
        columns.forEach((column, index) => {
          if (!column.summary.readability.measurable) row[index + 2] = 'Unavailable (no prose sentences)';
        });
      }
      if ((data.viewpoints || []).length) {
        const total = data.viewpoints.reduce((sum, row) => sum + row.words, 0) || 1;
        tables['14 points of view'] = [['Point of view', 'Scenes', 'Words', 'Share %', 'Dialogue %', 'Words per sentence'],
          ...data.viewpoints.map(row => [row.pov, row.scenes, row.words,
            Math.round(row.words / total * 1000) / 10, row.dialogue, row.sentence])];
      }
      if ((data.summary.speakers || []).length) {
        tables['15 speakers'] = [['Speaker', 'Lines', 'Words', '% of dialogue'],
          ...data.summary.speakers.map(row => [row.name, row.lines, row.words, row.share])];
      }
      tables['16 chapters'] = [['Book', 'Chapter', 'Words', 'Sentences', 'Dialogue %', 'Status',
        'Reading ease', 'Reading ease band', 'Flesch-Kincaid grade', 'ARI', 'Passive %'],
        ...(data.chapters || []).map(chapter => {
          const summary = Prose.summarize(chapter.result, summaryOptions());
          const read = summary.readability;
          const value = key => read.measurable ? read[key] : 'Unavailable (no prose sentences)';
          return [chapter.bookTitle || currentBook()?.title || '', chapter.title,
            summary.overview.words, summary.overview.sentences, summary.dialogue.share, chapter.status || '',
            value('ease'), value('easeBand'), value('grade'), value('ari'), summary.passive.share];
        })];
      tables['17 tag adverbs'] = [['Tag', 'Count'], ...data.summary.tagAdverbs.map(row => [row.key, row.count])];
      tables['18 possible dialogue tags'] = [['Word', 'Count'], ...data.summary.candidates.map(row => [row.key, row.count])];
      tables['19 longest sentences'] = [['Sentence preview (up to 400 characters)', 'Words'],
        ...(data.summary.overview.longest?.words
          ? [[data.summary.overview.longest.text, data.summary.overview.longest.words]] : [])];
      tables['21 chapter sentence length'] = [['Book', 'Chapter', 'Tier', 'Sentence count', '% of chapter sentences'],
        ...(data.chapters || []).flatMap(chapter => Prose.summarize(chapter.result, summaryOptions()).tiers.map(tier =>
          [chapter.bookTitle || currentBook()?.title || '', chapter.title, tier.label, tier.count, tier.share]))];
      const files = {};
      for (const [name, rows] of Object.entries(tables)) files[`${name}.csv`] = Prose.csv(rows);
      files['report.md'] = Prose.reportMarkdown(`${data.title} — prose insights`, tables);
      return { tables, files };
    }

    function reportIdentity() {
      return JSON.stringify([view.worldId, view.bookId, view.chapter?.chapter, view.text,
        view.insightsScope, view.insightsStopWords, view.insightsIgnore, analysisOptions().key,
        (view.manuscript?.books || []).map(book => book.id).sort()]);
    }

    async function saveInsightsReport({ download = false } = {}) {
      const book = currentBook();
      if (!book || reportBusy) return null;
      const worldId = view.worldId;
      const scope = view.insightsScope;
      const identity = reportIdentity();
      reportBusy = true;
      renderInsightsView();
      try {
        if (!await flush() || reportIdentity() !== identity) return null;
        // Book/series results may have outlived edits to another chapter.
        // Remeasure from saved versions, then hold this exact snapshot.
        const data = await measureScope(scope);
        if (!data || reportIdentity() !== identity || (scope === 'chapter' && chapterText !== view.text)) return null;
        const context = { schema_version: 1, book: book.id, scope,
          chapter: scope === 'chapter' ? view.chapter?.chapter : null,
          books: scope === 'series' ? (view.manuscript?.books || []).map(row => row.id).sort() : [book.id],
          filters: { include_stop_words: Boolean(view.insightsStopWords), ignored_words: ignoreList(), limit: 40 },
          dialogue_style: dialogueStyle(), analysis: 'CartoVox browser prose analysis; heuristic readability and passive voice',
          book_versions: data.bookVersions || [],
          sources: data.chapters.map(chapter => ({ book: chapter.book || book.id,
            chapter: chapter.file, title: chapter.title, version: chapter.version })) };
        const { tables, files } = reportFiles(data);
        const generatedAt = Math.floor(Date.now() / 1000);
        tables['00 report context'] = [['Field', 'Value'], ['Scope', scope], ['Title', data.title],
          ['Book', book.id], ['Generated UTC', new Date(generatedAt * 1000).toISOString()],
          ['Include stop words', context.filters.include_stop_words ? 'Yes' : 'No'],
          ['Ignored words', context.filters.ignored_words.join(', ')], ['Ranked table limit', 40],
          ['Dialogue style', context.dialogue_style], ['Analysis', context.analysis],
          ['Unavailable values', 'Unavailable means a value cannot be measured; readability needs prose sentences.'],
          ['Percentages', 'Values are percentage points (0–100), not spreadsheet fractions.']];
        tables['20 source versions'] = [['Book', 'Chapter', 'Title', 'Source version (SHA-256 prefix)'],
          ...context.sources.map(source => [source.book, source.chapter, source.title, source.version]),
          ...context.book_versions.map(source => [source.book, 'manuscript.json', 'Book metadata', source.version])];
        // Rebuild text companions after adding provenance tables.
        for (const [name, rows] of Object.entries(tables)) files[`${name}.csv`] = Prose.csv(rows);
        files['report.md'] = Prose.reportMarkdown(`${data.title} — prose insights`, tables);
        const result = await trackWork(() => runCommand({
          action: 'save_report', book: book.id,
          report: {
            scope: data.scope, files,
            data: { scope: data.scope, title: data.title, generated_at: generatedAt,
                    context, overview: data.summary.overview, tables, books: (data.columns || []).map(column => column.title) },
          },
        }), { control: el(download ? ids.insightsXlsx : ids.insightsSave), working: download ? t('Exporting…') : t('Saving…'),
              notice: { title: t('Still saving the Insights report'),
                        detail: t('The tables are being written beside the book’s exports.') } });
        if (!result?.report) return null;
        if (download && reportIdentity() === identity && result.report.files.includes('report.xlsx')) {
          deps.openExternal(manuscriptUrl(worldId, '/export', {
            book: book.id, format: 'insights-xlsx', report: result.report.path,
          }), '_blank');
        }
        announceInteraction('completed', t('Insights report saved'),
          t('{count} files under {path} in the world folder.', { count: result.report.files.length, path: result.report.path }));
        return result.report;
      } catch (error) {
        announceInteraction('unavailable', t('Insights export could not be saved'), error.message || t('Measure and try again.'));
        return null;
      } finally {
        reportBusy = false;
        renderInsightsView();
      }
    }

    // ------------------------------------------------------------------
    // Wiring
    // ------------------------------------------------------------------

    function bind() {
      listen(el(ids.insightsToggle), 'click', () => { setInsightsOpen(!view.insightsOpen); });
      listen(el(ids.insightsClose), 'click', () => { setInsightsOpen(false); });
      listen(el(ids.insightsSave), 'click', () => { saveInsightsReport(); });
      listen(el(ids.insightsXlsx), 'click', () => { saveInsightsReport({ download: true }); });
      for (const id of [ids.insightsScope, ids.insightsScope2]) {
        listen(el(id), 'click', event => {
          const button = event?.target?.closest?.('[data-insights-scope]');
          if (button) setScope(button.dataset.insightsScope);
        });
      }
      listen(el(ids.insightsBody), 'click', event => {
        if (event?.target?.closest?.('[data-insights-open]')) setInsightsOpen(true);
      });
      listen(el(ids.insightsBody2), 'change', event => {
        const target = event?.target;
        if (target?.id === 'manuscript-insights-stop') { view.insightsStopWords = Boolean(target.checked); refreshInsights(); }
        if (target?.id === 'manuscript-insights-ignore') { view.insightsIgnore = String(target.value || ''); refreshInsights(); refreshLenses(); }
        if (target?.id === 'manuscript-words-sort') setWordList('sort', String(target.value || 'count'));
        if (target?.id === 'manuscript-words-chapter') setWordList('chapter', Number(target.value));
        if (target?.id === 'manuscript-words-common') setWordList('common', !target.checked);
      });
      listen(el(ids.insightsBody2), 'input', event => {
        if (event?.target?.id === 'manuscript-words-find') setWordList('query', String(event.target.value || ''));
      });
      listen(el(ids.insightsBody2), 'click', event => {
        if (event?.target?.closest?.('#manuscript-words-csv')) { exportWordList(); return; }
        if (event?.target?.closest?.('[data-words-more]')) { wordList.shown += WORD_PAGE; renderWordList(); return; }
        const character = event?.target?.closest?.('[data-create-character]');
        if (character) { createCharacter(character.dataset.createCharacter.replace(/^\p{Ll}/u, ch => ch.toUpperCase())); return; }
        const button = event?.target?.closest?.('[data-open-chapter]');
        if (button && view.bookId) openChapter(view.bookId, button.dataset.openChapter);
      });
      listen(el(ids.lensMenu), 'change', event => {
        const input = event?.target;
        if (input?.dataset?.lens) setLens(input.dataset.lens, input.checked);
      });
      renderLensMenu();
    }

    function dispose() {
      if (chapterTimer) { cancel(chapterTimer); chapterTimer = null; }
      if (worker) { try { worker.terminate(); } catch (error) { /* ignore */ } }
      worker = null;
      pending.clear();
      cache.clear();
    }

    const insights = {
      renderInsights, renderInsightsView, renderInsightsState, setInsightsOpen,
      setInsightsScope: setScope, refreshInsights, scheduleChapterInsights, measureChapter,
      chapterStatusLine, chapterInsights: () => chapterResult,
      lensFlags, lensContext, setLens, renderLensMenu, saveInsightsReport, createCharacter,
      bindInsights: bind, disposeInsights: dispose,
    };
    Object.assign(hub, insights);
    return insights;
  }

  return Object.freeze({ create, viewpointRows, LENS_KEY, LENSES, SCOPES });
}));
