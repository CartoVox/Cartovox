/* Manuscript tools: the word-processor habits an author reaches for.

   Find and replace with match case, whole words and regular expressions
   (in the chapter, or across the book through the server, which keeps
   history); comments anchored in the prose, with replies, resolved and
   reopened, their words in the manifest; named versions and a
   paragraph-then-word diff between any two copies (or a copy and the
   chapter now), side by side or inline; focus mode; timed sprints; a daily goal with a streak; and
   the shortcuts sheet. Nothing here touches the world. */
(function attachAtlasManuscriptTools(root, factory) {
  const text = typeof module === 'object' && module.exports ? require('./manuscript-text.js') : root.AtlasManuscriptText;
  const api = factory(text);
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasManuscriptTools = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function manuscriptToolsModule(Text) {
  'use strict';
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps the device's own, as toLocaleString() wrote it.
  const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

  const { wordCount, formatWords, formatStamp } = Text;
  const NOTE_DEBOUNCE_MS = 700;
  const GOAL_DEBOUNCE_MS = 4000;
  const DIFF_WORD_LIMIT = 1200;
  const SHORTCUTS = Object.freeze([
    ['Ctrl/Cmd + S', 'Save now'],
    ['Ctrl/Cmd + B, I', 'Bold, italic'],
    ['Ctrl/Cmd + F', 'Find in book'],
    ['Ctrl/Cmd + G', 'Find next in this chapter'],
    ['Ctrl/Cmd + Shift + F', 'Focus mode'],
    ['Ctrl/Cmd + Shift + Enter', 'Full screen, only the page'],
    ['Ctrl/Cmd + Alt + N', 'Comment on the selected words'],
    ['Ctrl/Cmd + Shift + D', 'Keep the selected passage for later'],
    ['Ctrl/Cmd + Shift + X', 'Mark a detail to revisit'],
    ['Ctrl/Cmd + Alt + ↓ / ↑', 'Next or previous scene, into the next chapter at the end'],
    ['Ctrl/Cmd + /', 'This sheet'],
    ['?', 'This sheet outside prose and form fields'],
    ['[[', 'Link a vault page'],
    ['Tab / Shift + Tab', 'Indent or outdent a list item'],
    ['Escape', 'Close the link menu'],
  ]);

  // The reader's language where a catalogue is loaded (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  function dayKey(date) {
    return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
  }

  /* The Session log across every book of the world: the words of each of
     the last `days` days per book, the run of days with any words up to
     today (a day not yet written today does not break it), and the words
     by hour of the day. `pending` is what this sitting wrote and has not
     saved yet: {book, words, hours}. */
  function sessionLog(books, today, { days = 14, pending = null } = {}) {
    const rows = (books || []).map(book => ({
      id: book.id, title: book.title, log: { ...(book.goals?.log || {}) },
      hours: Array.from({ length: 24 }, (_, hour) => Number(book.goals?.hours?.[hour] || 0)),
    }));
    const extra = pending && rows.find(row => row.id === pending.book);
    if (extra) {
      extra.log[today] = Number(extra.log[today] || 0) + Number(pending.words || 0);
      for (const [hour, words] of Object.entries(pending.hours || {})) extra.hours[Number(hour)] += Number(words) || 0;
    }
    const start = new Date(`${today}T12:00:00`);
    const dayAt = back => { const date = new Date(start); date.setDate(date.getDate() - back); return dayKey(date); };
    const total = date => rows.reduce((sum, row) => sum + Number(row.log[date] || 0), 0);
    const recent = Array.from({ length: days }, (_, back) => {
      const date = dayAt(back);
      return { date, total: total(date), books: rows.map(row => Number(row.log[date] || 0)) };
    });
    let streak = 0;
    for (let back = total(today) ? 0 : 1; back < 800 && total(dayAt(back)) > 0; back += 1) streak += 1;
    const hours = Array.from({ length: 24 }, (_, hour) => rows.reduce((sum, row) => sum + row.hours[hour], 0));
    return { books: rows.map(row => ({ id: row.id, title: row.title })), days: recent, streak, hours };
  }

  /* Where the whole book stands against its target and finish date, the
     way Scrivener's and Dabble's project targets read: the words still to
     write, and how many a day that asks for from today (inclusive) to the
     finish date (inclusive). `target` falls back to the chapters' own
     targets when the book has none. `writingDays` are the weekdays the
     author writes on (Monday 0 to Sunday 6, as manuscript.json keeps
     them); only those days share out the words left, as Dabble's days
     off and Scrivener's writing days do. */
  function bookPace({ words = 0, target = 0, deadline = '', today = '', writingDays = null } = {}) {
    const goal = Math.max(0, Number(target) || 0);
    const done = Math.max(0, Number(words) || 0);
    if (!goal) return null;
    const left = Math.max(0, goal - done);
    const share = Math.min(100, Math.round((done / goal) * 100));
    const pace = { goal, done, left, share, days: null, perDay: null, late: false, everyDay: true };
    if (!deadline || !today || !left) return pace;
    const start = Date.UTC(...today.split('-').map((part, index) => Number(part) - (index === 1 ? 1 : 0)));
    const end = Date.UTC(...deadline.split('-').map((part, index) => Number(part) - (index === 1 ? 1 : 0)));
    const span = Math.round((end - start) / 86400000) + 1;
    if (!Number.isFinite(span)) return pace;
    if (span < 1) return { ...pace, late: true, days: 0 };
    const chosen = new Set((writingDays || []).map(Number).filter(day => day >= 0 && day <= 6));
    if (!chosen.size || chosen.size === 7) return { ...pace, days: span, perDay: Math.ceil(left / span) };
    let days = 0;
    for (let step = 0; step < span; step += 1) {
      if (chosen.has(weekdayOf(start + step * 86400000))) days += 1;
    }
    if (!days) return { ...pace, days: 0, everyDay: false, noDays: true };
    return { ...pace, days, everyDay: false, perDay: Math.ceil(left / days) };
  }

  /* The weekday of a UTC midnight in milliseconds, Monday 0 to Sunday 6. */
  function weekdayOf(time) {
    return (new Date(time).getUTCDay() + 6) % 7;
  }

  /* The last `count` days of the goal log, oldest first, today last. */
  function historyDays(log, today, count = 30) {
    const rows = [];
    const date = new Date(`${today}T12:00:00`);
    if (Number.isNaN(date.getTime())) return rows;
    date.setDate(date.getDate() - (count - 1));
    for (let step = 0; step < count; step += 1) {
      const key = dayKey(date);
      rows.push({ date: key, words: Math.max(0, Number((log || {})[key] || 0)) });
      date.setDate(date.getDate() + 1);
    }
    return rows;
  }

  /* Longest common subsequence over two token arrays: the ops that turn
     `a` into `b`, as [kind, token] with kind equal/delete/insert. */
  function diffTokens(a, b) {
    const n = a.length;
    const m = b.length;
    const table = new Array(n + 1);
    for (let i = 0; i <= n; i += 1) table[i] = new Uint16Array(m + 1);
    for (let i = n - 1; i >= 0; i -= 1) {
      for (let j = m - 1; j >= 0; j -= 1) {
        table[i][j] = a[i] === b[j] ? table[i + 1][j + 1] + 1 : Math.max(table[i + 1][j], table[i][j + 1]);
      }
    }
    const ops = [];
    let i = 0;
    let j = 0;
    while (i < n && j < m) {
      if (a[i] === b[j]) { ops.push(['equal', a[i]]); i += 1; j += 1; }
      else if (table[i + 1][j] >= table[i][j + 1]) { ops.push(['delete', a[i]]); i += 1; }
      else { ops.push(['insert', b[j]]); j += 1; }
    }
    while (i < n) { ops.push(['delete', a[i]]); i += 1; }
    while (j < m) { ops.push(['insert', b[j]]); j += 1; }
    return ops;
  }

  /* Paragraphs as the author reads them: CartoVox's own comments (layout,
     scene and note anchors) are noise in a comparison. */
  function paragraphs(markdown) {
    return String(markdown || '').replace(/\r\n?/g, '\n').replace(/<!--\s*\/?atlas:[^>]*-->/g, '')
      .split(/\n[ \t]*\n+/).map(row => row.trim()).filter(Boolean);
  }

  /* Two paragraphs are the same paragraph rewritten when they share
     enough words; the diff then shows the words rather than a swap. */
  function similar(a, b) {
    const left = new Set(a.toLowerCase().match(/[\p{L}\p{N}]+/gu) || []);
    const right = new Set(b.toLowerCase().match(/[\p{L}\p{N}]+/gu) || []);
    if (!left.size || !right.size) return false;
    let shared = 0;
    for (const word of left) if (right.has(word)) shared += 1;
    return shared / Math.max(left.size, right.size) >= 0.4;
  }

  /* Paragraph-level diff first, then words inside rewritten paragraphs. */
  function diffMarkdown(before, after) {
    const a = paragraphs(before);
    const b = paragraphs(after);
    const n = a.length;
    const m = b.length;
    const table = new Array(n + 1);
    for (let i = 0; i <= n; i += 1) table[i] = new Uint16Array(m + 1);
    for (let i = n - 1; i >= 0; i -= 1) {
      for (let j = m - 1; j >= 0; j -= 1) {
        table[i][j] = a[i] === b[j] ? table[i + 1][j + 1] + 1 : Math.max(table[i + 1][j], table[i][j + 1]);
      }
    }
    const rows = [];
    let i = 0;
    let j = 0;
    const change = (left, right) => {
      const x = left.split(/(\s+)/);
      const y = right.split(/(\s+)/);
      const words = x.length <= DIFF_WORD_LIMIT && y.length <= DIFF_WORD_LIMIT ? diffTokens(x, y) : [['delete', left], ['insert', right]];
      return { kind: 'change', before: left, after: right, words };
    };
    while (i < n && j < m) {
      if (a[i] === b[j]) { rows.push({ kind: 'equal', text: a[i] }); i += 1; j += 1; }
      else if (table[i + 1][j + 1] === table[i + 1][j] && table[i + 1][j + 1] === table[i][j + 1] && similar(a[i], b[j])) {
        rows.push(change(a[i], b[j])); i += 1; j += 1;
      } else if (table[i + 1][j] >= table[i][j + 1]) { rows.push({ kind: 'delete', text: a[i] }); i += 1; }
      else { rows.push({ kind: 'insert', text: b[j] }); j += 1; }
    }
    while (i < n) { rows.push({ kind: 'delete', text: a[i] }); i += 1; }
    while (j < m) { rows.push({ kind: 'insert', text: b[j] }); j += 1; }
    return rows;
  }

  function create(ctx) {
    const { view, editor, ids, hub, deps, el, listen, setHtml } = ctx;
    const trackWork = (task, options) => Helpers.trackWork(task, options);
    const { document, escapeHtml, announceInteraction, requestConfirmation, requestTextInput, schedule, cancel, copyText } = deps;

    const api = (...args) => hub.api(...args);
    const manuscriptUrl = (...args) => hub.manuscriptUrl(...args);
    const runCommand = (...args) => hub.runCommand(...args);
    const currentBook = (...args) => hub.currentBook(...args);
    const applyManuscript = (...args) => hub.applyManuscript(...args);
    const flush = (...args) => hub.flush(...args);
    const replaceText = (...args) => hub.replaceText(...args);
    const setSideTab = (...args) => hub.setSideTab(...args);
    const searchBook = (...args) => hub.searchBook(...args);
    const render = (...args) => hub.render(...args);
    const renderReadState = (...args) => hub.renderReadState(...args);

    view.focusMode = false;
    view.fullScreen = false;
    // This sitting: when the first word was written and how many since.
    view.sitting = { started: 0, words: 0 };
    view.pendingHours = {};
    /* How strongly the paragraphs around the caret are dimmed: off, soft or
       strong, remembered on this device and independent of Focus. */
    const DIM_KEY = 'cartovox.manuscriptDim.v1';
    const DIM_LEVELS = ['off', 'soft', 'strong'];
    view.dim = (() => {
      try {
        const saved = globalThis.localStorage?.getItem?.(DIM_KEY);
        return DIM_LEVELS.includes(saved) ? saved : 'off';
      } catch (error) { return 'off'; }
    })();
    view.sprint = null;
    view.diffOpen = false;
    view.diffStamp = null;
    // Two versions side by side, or one column with the changes inline.
    view.diffSide = true;
    view.todayWritten = 0;

    let noteTimers = new Map();
    const noteEdits = new Map();
    let goalTimer = null;
    let logging = null;
    let tallyFor = '';
    let sprintTimer = null;
    let lastCount = new Map();
    let diffData = null;

    // ------------------------------------------------------------------
    // Find and replace
    // ------------------------------------------------------------------

    function findOptions() {
      return {
        case: Boolean(el(ids.findCase)?.checked),
        whole: Boolean(el(ids.findWhole)?.checked),
        regex: Boolean(el(ids.findRegex)?.checked),
      };
    }

    /* The same pattern the server builds, for the open chapter. */
    function findPattern(query, options = findOptions()) {
      const needle = options.regex ? String(query || '') : String(query || '').replace(/\s+/g, ' ').trim();
      if (!needle) return null;
      let body = options.regex ? needle : needle.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
      if (options.whole) body = `(?<![\\p{L}\\p{N}'’])(?:${body})(?![\\p{L}\\p{N}'’])`;
      try {
        return new RegExp(body, options.case ? 'gu' : 'giu');
      } catch (error) {
        announceInteraction('unavailable', t('Not a valid pattern'), error.message);
        return null;
      }
    }

    function findQuery() {
      return String(el(ids.replaceFind)?.value || el(ids.bookSearch)?.value || '');
    }

    function findNext() {
      const pattern = findPattern(findQuery());
      if (!pattern || !editor.surface?.findNext) return null;
      const hit = editor.surface.findNext(pattern);
      if (!hit) announceInteraction('unavailable', t('Not in this chapter'), t('“{text}” was not found here.', { text: findQuery() }));
      return hit;
    }

    function replaceOne() {
      const pattern = findPattern(findQuery());
      if (!pattern || !editor.surface?.selectionText) return null;
      const replacement = String(el(ids.replaceWith)?.value || '');
      const selected = editor.surface.selectionText();
      pattern.lastIndex = 0;
      const match = selected ? pattern.exec(selected) : null;
      if (!(match && match.index === 0 && match[0].length === selected.length)) return findNext();
      pattern.lastIndex = 0;
      editor.surface.replaceSelection(selected.replace(pattern, findOptions().regex ? replacement : replacement.replace(/\$/g, '$$$$')));
      // The replacement is done, and says so; whether another match follows
      // is a second, separate answer. A last replacement used to end on
      // "Unavailable: not in this chapter", which read as if it had failed.
      const next = findPattern(findQuery());
      const hit = next && editor.surface.findNext ? editor.surface.findNext(next) : null;
      announceInteraction('completed', 'Replaced 1',
        hit ? 'The next match is selected.' : 'No more matches in this chapter.');
      return hit;
    }

    function replaceAllInChapterWithOptions() {
      if (!view.chapter) return 0;
      const pattern = findPattern(String(el(ids.replaceFind)?.value || ''));
      if (!pattern) { announceInteraction('unavailable', t('No text replaced'), t('Enter text to find.')); return 0; }
      const replacement = String(el(ids.replaceWith)?.value || '');
      let count = 0;
      const next = view.text.replace(pattern, (...args) => {
        count += 1;
        if (!findOptions().regex) return replacement;
        return replacement.replace(/\$(\d)/g, (_, index) => args[Number(index)] ?? '');
      });
      if (!count) {
        announceInteraction('unavailable', t('No text replaced'), t('“{text}” is not in this chapter.', { text: el(ids.replaceFind)?.value || '' }));
        return 0;
      }
      replaceText(next);
      announceInteraction('completed', count === 1 ? t('1 replacement ready') : t('{count} replacements ready', { count }),
        t('The previous text stays in Versions.'));
      return count;
    }

    /* Chapters of any book the server rewrote (a change of names across
       every book, or its undo): those of the open chapter's book go on to
       adoptChapters. Each row names its book. */
    function adoptBookChapters(rows) {
      const book = view.chapter?.book;
      adoptChapters((rows || []).filter(row => row.book === book));
      return true;
    }

    /* Chapters the server rewrote (a replace or its undo): the open one is
       taken up by the editor as saved, the rest are only listed again. */
    function adoptChapters(rows) {
      const open = view.chapter ? (rows || []).find(row => row.file === view.chapter.chapter) : null;
      if (!open) return;
      view.text = open.markdown;
      view.savedText = open.markdown;
      view.version = open.version || view.version;
      if (Array.isArray(open.history)) view.chapter.history = open.history;
      editor.text = open.markdown;
      editor.surface?.setText(open.markdown);
      hub.writeDraft();
      hub.setStatus('saved');
      hub.scheduleChapterInsights?.();
    }

    /* Whole-book replace is two steps: every match is listed first, each
       with its words around it and what it would become, to accept or
       skip; then the accepted ones (or all of them) are replaced. The
       preview carries the version of every chapter it read, so a chapter
       written in between refuses the replace rather than taking the
       wrong words, and the list is simply found again. */
    async function replaceInBook() {
      const book = currentBook();
      const find = String(el(ids.replaceFind)?.value || '');
      const replacement = String(el(ids.replaceWith)?.value || '');
      if (!book || !find.trim()) { announceInteraction('unavailable', t('No text replaced'), t('Enter text to find.')); return null; }
      const options = findOptions();
      if (!await flush()) return null;
      const result = await trackWork(
        () => runCommand({ action: 'preview_replace_book', book: book.id, find, replace: replacement, ...options }),
        { control: el(ids.replaceBook), working: t('Finding…'),
          notice: { title: t('Still finding matches in “{book}”', { book: book.title }),
                    detail: t('Every chapter is being read.') } });
      const preview = result?.preview;
      if (!preview) return null;
      view.replacePreview = { book: book.id, find, replacement, options, matches: preview.matches || [],
                              versions: preview.versions || {}, total: Number(preview.total) || 0,
                              truncated: Boolean(preview.truncated), skipped: new Set() };
      renderReplacePreview();
      if (!view.replacePreview.total) {
        announceInteraction('unavailable', t('No text replaced'), t('“{text}” is not in this book.', { text: find }));
      }
      return preview;
    }

    function renderReplacePreview() {
      const host = el(ids.replacePreview);
      const plan = view.replacePreview;
      if (host) host.classList.toggle('hidden', !plan);
      const list = el(ids.replacePreviewList);
      const summary = el(ids.replacePreviewSummary);
      if (!plan) {
        if (list) list.innerHTML = '';
        if (summary) summary.textContent = '';
        return;
      }
      const accepted = plan.matches.length - plan.skipped.size;
      if (summary) {
        summary.textContent = plan.total
          ? `${plan.total === 1 ? t('1 match') : t('{count} matches', { count: plan.total })} · ${t('{count} to replace', { count: accepted })}`
            + (plan.truncated ? ` · ${t('The first {count} are listed; Replace all changes every one.', { count: plan.matches.length })}` : '')
          : t('Nothing matched.');
      }
      if (list) {
        let title = '';
        list.innerHTML = plan.matches.map((row, index) => {
          const heading = row.title !== title ? `<li class="manuscript-replace-chapter">${escapeHtml(row.title)}</li>` : '';
          title = row.title;
          const on = !plan.skipped.has(index);
          return `${heading}<li class="manuscript-replace-row${on ? '' : ' is-skipped'}"><label>`
            + `<input type="checkbox" data-replace-index="${index}"${on ? ' checked' : ''} aria-label="${escapeHtml(t('Replace this match'))}">`
            + `<span class="manuscript-replace-context">…${escapeHtml(row.before)}<del>${escapeHtml(row.text)}</del>`
            + `<ins>${escapeHtml(row.replacement)}</ins>${escapeHtml(row.after)}…</span></label></li>`;
        }).join('');
      }
      const acceptedButton = el(ids.replaceAccepted);
      if (acceptedButton) acceptedButton.disabled = !accepted;
      const every = el(ids.replaceEvery);
      if (every) every.disabled = !plan.total;
    }

    function skipMatch(index, skip) {
      const plan = view.replacePreview;
      if (!plan || !(index >= 0 && index < plan.matches.length)) return;
      if (skip) plan.skipped.add(index);
      else plan.skipped.delete(index);
      renderReplacePreview();
    }

    function closeReplacePreview() {
      view.replacePreview = null;
      renderReplacePreview();
    }

    /* `every` replaces each match the preview found (and any past its list);
       otherwise only the accepted ones, by their place in each chapter. */
    async function applyReplace(every = false) {
      const plan = view.replacePreview;
      const book = currentBook();
      if (!plan || !book || book.id !== plan.book) return null;
      const accept = {};
      plan.matches.forEach((row, index) => {
        if (every || !plan.skipped.has(index)) (accept[row.file] = accept[row.file] || []).push(row.start);
      });
      if (!Object.keys(accept).length) { announceInteraction('unavailable', t('No text replaced'), t('Every match is skipped.')); return null; }
      if (!await flush()) return null;
      const body = { action: 'replace_book', book: book.id, find: plan.find, replace: plan.replacement,
                     ...plan.options, versions: plan.versions };
      if (!(every && plan.truncated)) body.accept = accept;
      const result = await trackWork(() => runCommand(body),
        { control: el(every ? ids.replaceEvery : ids.replaceAccepted), working: t('Replacing…'),
          notice: { title: t('Still replacing across “{book}”', { book: book.title }),
                    detail: t('Every chapter is being rewritten and its previous text kept in history.') } });
      const replaced = result?.replaced;
      if (!replaced) {
        // Most often a chapter changed since the matches were listed: list
        // them again from the book as it is now.
        await replaceInBook();
        return null;
      }
      adoptChapters(replaced.chapters);
      closeReplacePreview();
      view.replaceUndo = Boolean(replaced.undo);
      renderReplaceUndo();
      render();
      announceInteraction('completed', replaced.replaced === 1 ? t('1 replacement made')
        : t('{count} replacements made', { count: replaced.replaced }),
        replaced.chapters.length ? t('In {chapters}.', { chapters: replaced.chapters.map(row => row.title).join(', ') }) : t('Nothing matched.'));
      if (view.bookSearch) searchBook();
      return replaced;
    }

    function renderReplaceUndo() {
      const button = el(ids.replaceUndo);
      if (button) button.classList.toggle('hidden', !view.replaceUndo);
    }

    /* The whole replace taken back in one step, every chapter it changed.
       A chapter written since refuses it (the server keeps both texts in
       Versions), so nothing typed after the replace is lost. */
    async function undoReplace() {
      const book = currentBook();
      if (!book) return null;
      if (!await flush()) return null;
      const result = await trackWork(() => runCommand({ action: 'undo_replace_book', book: book.id }),
        { control: el(ids.replaceUndo), working: t('Undoing…'),
          notice: { title: t('Still undoing the replace in “{book}”', { book: book.title }), detail: '' } });
      view.replaceUndo = false;
      renderReplaceUndo();
      const undone = result?.undone;
      if (!undone) return null;
      adoptChapters(undone.chapters);
      render();
      announceInteraction('completed', t('Replace undone'),
        t('In {chapters}.', { chapters: undone.chapters.map(row => row.title).join(', ') }));
      if (view.bookSearch) searchBook();
      return undone;
    }

    // ------------------------------------------------------------------
    // Comments: notes on the selected words, with a thread of replies,
    // resolved and reopened. The anchor is a mark in the chapter
    // (`<!-- atlas:note id=… -->`), the words live in the manifest, and
    // exports leave both out.
    // ------------------------------------------------------------------

    function noteBodies() {
      return Array.isArray(view.chapter?.annotations) ? view.chapter.annotations : [];
    }

    const openComments = rows => (Array.isArray(rows)
      ? rows.filter(row => !row.resolved && String(row.text || '').trim()).length : 0);

    /* Open comments in the chapter on screen, or null for any other (the
       chapter list then reads the saved ones). */
    function liveCommentCount(chapterId) {
      return view.chapter && view.chapter.chapter === chapterId ? openComments(noteBodies()) : null;
    }

    function nextNoteId() {
      let highest = 0;
      const ids_ = noteBodies().map(row => row.id).concat((editor.surface?.noteRanges?.() || []).map(row => row.id));
      for (const id of ids_) {
        const match = /^n(\d+)$/.exec(String(id || ''));
        if (match) highest = Math.max(highest, Number(match[1]));
      }
      return `n${highest + 1}`;
    }

    function addNote() {
      if (!view.chapter || !editor.surface?.addNote) return null;
      const id = nextNoteId();
      if (!editor.surface.addNote(id)) {
        announceInteraction('unavailable', t('Select the words first'), '');
        return null;
      }
      setSideTab('plan');
      renderNotes();
      const box = el(ids.notesList)?.querySelector?.(`[data-note-text="${id}"]`);
      if (box && typeof box.focus === 'function') box.focus();
      return id;
    }

    function scheduleNoteSave(id, text) {
      if (noteTimers.has(id)) cancel(noteTimers.get(id));
      const edit = {text, chapter: view.chapter?.chapter, book: view.bookId, world: view.worldId};
      noteEdits.set(id, edit);
      noteTimers.set(id, schedule(() => sendComment(id, edit), NOTE_DEBOUNCE_MS));
    }

    async function sendComment(id, edit) {
      if (edit.task) return edit.task;
      if (noteEdits.get(id) !== edit || edit.chapter !== view.chapter?.chapter
          || edit.book !== view.bookId || edit.world !== view.worldId) return;
      if (noteTimers.has(id)) cancel(noteTimers.get(id));
      noteTimers.delete(id);
      edit.task = saveNote(id, edit.text);
      try {
        if (await edit.task && noteEdits.get(id) === edit) noteEdits.delete(id);
      } finally { edit.task = null; }
    }

    globalThis.CartoVoxClose?.watch('comments', () => noteEdits.size && 'Comments in Write',
      () => Promise.all([...noteEdits].map(([id, edit]) => sendComment(id, edit))));


    /* A comment change sent to the server; what comes back is the
       chapter's comments, kept on the chapter and in the book's chapter
       list, so the Comments filter counts the change at once. */
    async function noteCommand(command) {
      if (!view.chapter) return null;
      const bookId = view.bookId;
      const chapterId = view.chapter.chapter;
      const result = await runCommand({ book: bookId, chapter: chapterId, by: hub.suggestName?.() || '', ...command });
      const annotations = result?.notes?.annotations;
      if (!Array.isArray(annotations)) return result;
      if (view.chapter && view.bookId === bookId && view.chapter.chapter === chapterId) view.chapter.annotations = annotations;
      const row = (view.manuscript?.books || []).find(book => book.id === bookId)?.chapters?.find(item => item.file === chapterId);
      if (row) row.annotations = annotations;
      hub.renderChapters?.();
      return result;
    }

    async function saveNote(id, text) {
      const before = noteBodies().find(row => row.id === id);
      const result = await noteCommand({ action: 'set_note', note: id, text: String(text || '') });
      // Its first words give a comment a byline, a reply box and Resolve.
      if (!String(before?.text || '').trim() && String(text || '').trim()) renderNotes();
      return result;
    }

    async function resolveNote(id, resolved = true) {
      const body = noteBodies().find(row => row.id === id);
      if (!body || !String(body.text || '').trim()) return null;
      noteEdits.delete(id);
      if (noteTimers.has(id)) { cancel(noteTimers.get(id)); noteTimers.delete(id); }
      const box = el(ids.notesList)?.querySelector?.(`[data-note-text="${id}"]`);
      const result = await noteCommand({ action: 'set_note', note: id, text: box ? box.value : body.text, resolved: Boolean(resolved) });
      renderNotes();
      return result;
    }

    async function replyToNote(id, text) {
      const reply = String(text || '').trim();
      if (!reply) return null;
      const result = await noteCommand({ action: 'reply_note', note: id, text: reply });
      // Sent: the reply box starts empty again.
      const box = el(ids.notesList)?.querySelector?.(`[data-note-reply-text="${id}"]`);
      if (result?.notes && box) box.value = '';
      renderNotes();
      return result;
    }

    async function removeReply(id, index) {
      const result = await noteCommand({ action: 'reply_note', note: id, remove: Number(index) });
      renderNotes();
      return result;
    }

    async function deleteNote(id) {
      if (!view.chapter) return null;
      // A comment has no undo: the anchor leaves the chapter and the words
      // and replies go with it. Ask, the way every other destructive action
      // here asks.
      const confirmed = await requestConfirmation({
        eyebrow: 'Comments',
        title: 'Remove this comment?',
        description: 'The comment, its replies and its anchor in the chapter are removed. The chapter text is not changed.',
        confirmLabel: 'Remove comment',
      });
      if (!confirmed || !view.chapter) return null;
      editor.surface?.removeNote?.(id);
      // A thread mark goes with its comment.
      const result = await noteCommand({ action: 'set_note', note: id, text: '', thread: '', role: '' });
      renderNotes();
      return result;
    }

    /* "Ann · 11 Nov 2026, 14:30:05": who wrote a comment or reply, and when. */
    function noteByline(by, seconds) {
      const when = Number(seconds) > 0 ? new Date(Number(seconds) * 1000) : null;
      const time = when && !Number.isNaN(when.getTime())
        ? when.toLocaleString(globalThis.AtlasInterfaceLanguage?.locale?.(), { dateStyle: 'medium', timeStyle: 'medium' }) : '';
      return [String(by || ''), time].filter(Boolean).join(' · ');
    }

    /* Resolved comments keep their anchor, unhighlighted: one rule naming
       their ids, so the page is never walked to restyle them. */
    function renderResolvedAnchors(rows) {
      const head = globalThis.document?.head;
      if (!head || typeof document.createElement !== 'function') return;
      let sheet = document.getElementById?.('manuscript-resolved-comments');
      const resolved = rows.filter(row => row.resolved).map(row => String(row.id).replace(/[^A-Za-z0-9_-]/g, ''));
      const rule = resolved.length
        ? `${resolved.map(id => `.manuscript-prose [data-note-id="${id}"]`).join(',')}{background:none;border-bottom:0;}` : '';
      if (!sheet) {
        if (!rule) return;
        sheet = document.createElement('style');
        sheet.id = 'manuscript-resolved-comments';
        head.appendChild(sheet);
      }
      if (sheet.textContent !== rule) sheet.textContent = rule;
    }

    /* A comment may mark its words as the setup or the payoff of a named
       thread (world/manuscript/threads.py); the Outline's Threads lane
       and the Checks read the marks. */
    function threadHtml(row) {
      const id = escapeHtml(row.id);
      const role = row.role || '';
      const options = [['', t('Not a thread')], ['setup', t('Setup of a thread')], ['payoff', t('Payoff of a thread')]]
        .map(([value, label]) => `<option value="${value}"${value === role ? ' selected' : ''}>${escapeHtml(label)}</option>`).join('');
      const names = [...new Set((currentBook()?.chapters || []).flatMap(chapter => (chapter.annotations || []).map(note => note.thread))
        .concat(noteBodies().map(note => note.thread)).filter(Boolean))];
      return `<div class="ms-note-thread">
          <select data-note-role="${id}" aria-label="${escapeHtml(t('Thread mark'))}">${options}</select>
          <input type="text" data-note-thread="${id}" maxlength="80" list="ms-thread-names-${id}" value="${escapeHtml(row.thread || '')}" placeholder="${escapeHtml(t('Thread name'))}" aria-label="${escapeHtml(t('Thread name'))}"${role ? '' : ' hidden'}>
          <datalist id="ms-thread-names-${id}">${names.map(name => `<option value="${escapeHtml(name)}"></option>`).join('')}</datalist>
        </div>`;
    }

    /* The thread mark saved with the comment's words as they stand; no
       role or no name unmarks it. */
    async function saveThread(id) {
      const list = el(ids.notesList);
      const role = list?.querySelector?.(`[data-note-role="${id}"]`)?.value || '';
      const field = list?.querySelector?.(`[data-note-thread="${id}"]`);
      if (field) field.hidden = !role;
      const name = role ? String(field?.value || '').trim() : '';
      if (role && !name) { field?.focus?.(); return null; }
      const box = list?.querySelector?.(`[data-note-text="${id}"]`);
      const body = noteBodies().find(row => row.id === id);
      noteEdits.delete(id);
      if (noteTimers.has(id)) { cancel(noteTimers.get(id)); noteTimers.delete(id); }
      // The comments are drawn afresh: a select or name of theirs (a thread
      // mark's, or the next one Tab reached) keeps the focus.
      const focused = list?.contains?.(document?.activeElement) ? document.activeElement : null;
      const held = focused && ['data-note-role', 'data-note-thread'].find(name => focused.hasAttribute?.(name));
      const heldId = held ? focused.getAttribute(held) : '';
      const result = await noteCommand({ action: 'set_note', note: id, text: box ? box.value : (body?.text || ''), thread: name, role });
      renderNotes();
      if (held && (!document?.activeElement || document.activeElement === document.body)) {
        [...(el(ids.notesList)?.querySelectorAll?.(`[${held}]`) || [])].find(node => node.getAttribute(held) === heldId)?.focus?.();
      }
      return result;
    }

    function noteHtml(row) {
      const id = escapeHtml(row.id);
      const quoted = row.orphan ? t('The commented words were removed') : (row.text.slice(0, 90) + (row.text.length > 90 ? '…' : ''));
      const byline = noteByline(row.by, row.created_at);
      const bylineHtml = byline ? `<span class="ms-note-byline">${escapeHtml(byline)}</span>` : '';
      const remove = `<button type="button" class="btn btn-ghost btn-sm" data-note-delete="${id}" title="${escapeHtml(t('Remove the comment, its replies and its anchor'))}">${escapeHtml(t('Remove'))}</button>`;
      const replies = (row.replies || []).map((reply, index) => `<li class="ms-note-reply">
            <span class="ms-note-byline">${escapeHtml(noteByline(reply.by, reply.at))}</span>
            <p>${escapeHtml(reply.text)}</p>
            ${row.resolved ? '' : `<button type="button" class="btn btn-ghost btn-sm ms-note-reply-remove" data-note-reply-remove="${id}" data-reply="${index}" aria-label="${escapeHtml(t('Remove reply'))}" title="${escapeHtml(t('Remove reply'))}">×</button>`}
          </li>`).join('');
      const thread = replies ? `<ol class="ms-note-replies">${replies}</ol>` : '';
      if (row.resolved) {
        return `<li class="ms-note resolved${row.orphan ? ' orphan' : ''}" data-note="${id}">
          <details>
            <summary><span class="ms-note-state">${escapeHtml(t('Resolved'))}</span> ${escapeHtml(quoted)}${row.thread ? ` <span class="ms-note-state">${escapeHtml(row.role === 'payoff' ? t('Payoff: {thread}', { thread: row.thread }) : t('Setup: {thread}', { thread: row.thread }))}</span>` : ''}</summary>
            ${bylineHtml}
            <p class="ms-note-body">${escapeHtml(row.body)}</p>
            ${thread}
            <div class="ms-note-tools">
              <button type="button" class="btn btn-ghost btn-sm" data-note-go="${id}">${escapeHtml(t('Go to the words'))}</button>
              <button type="button" class="btn btn-ghost btn-sm" data-note-resolve="${id}" data-resolved="false">${escapeHtml(t('Reopen'))}</button>
              ${remove}
            </div>
          </details>
        </li>`;
      }
      const saved = Boolean(String(row.body || '').trim());
      return `<li class="ms-note${row.orphan ? ' orphan' : ''}" data-note="${id}">
          <button type="button" class="ms-note-anchor" data-note-go="${id}" title="${escapeHtml(t('Go to the commented words'))}">${escapeHtml(quoted)}</button>
          ${bylineHtml}
          <textarea data-note-text="${id}" rows="2" maxlength="2000" placeholder="${escapeHtml(t('Why this matters, what to fix…'))}" aria-label="${escapeHtml(t('Comment'))}">${escapeHtml(row.body)}</textarea>
          ${threadHtml(row)}
          ${thread}
          ${saved ? `<div class="ms-note-reply-box">
            <textarea data-note-reply-text="${id}" rows="1" maxlength="2000" placeholder="${escapeHtml(t('Reply…'))}" aria-label="${escapeHtml(t('Reply'))}"></textarea>
            <button type="button" class="btn btn-ghost btn-sm" data-note-reply="${id}">${escapeHtml(t('Reply'))}</button>
          </div>` : ''}
          <div class="ms-note-tools">
            <button type="button" class="btn btn-ghost btn-sm" data-note-resolve="${id}" data-resolved="true"${saved ? '' : ' disabled'} title="${escapeHtml(t('Mark the comment done; it stays in the chapter, unhighlighted'))}">${escapeHtml(t('Resolve'))}</button>
            ${remove}
          </div>
        </li>`;
    }

    function renderNotes() {
      const list = el(ids.notesList);
      if (!list) return;
      if (!view.chapter) { setHtml(list, ''); renderResolvedAnchors([]); return; }
      // A chapter with no comments is not walked for anchors.
      const bodies = new Map(noteBodies().map(row => [row.id, row]));
      const ranges = bodies.size || String(view.text || '').includes('atlas:note') ? (editor.surface?.noteRanges?.() || []) : [];
      const rows = ranges.map(range => ({ ...bodies.get(range.id), ...range, body: bodies.get(range.id)?.text || '' }));
      for (const [id, body] of bodies) {
        if (!ranges.some(range => range.id === id)) rows.push({ ...body, id, text: '', body: body.text, orphan: true });
      }
      // Open threads first, each group in the order it stands in the chapter.
      rows.sort((a, b) => Number(Boolean(a.resolved)) - Number(Boolean(b.resolved)));
      renderResolvedAnchors(rows);
      const add = el(ids.noteAdd);
      if (add) add.disabled = !view.chapter;
      // What is being typed survives the redraw: a reply not yet sent, and
      // a comment's words not yet saved, with the caret where it was.
      const typing = new Map();
      let caret = null;
      for (const box of list.querySelectorAll?.('textarea') || []) {
        const key = box.dataset.noteText ? `text:${box.dataset.noteText}` : `reply:${box.dataset.noteReplyText}`;
        typing.set(key, box.value);
        if (document.activeElement === box) caret = { key, start: box.selectionStart, end: box.selectionEnd };
      }
      setHtml(list, rows.length ? rows.map(noteHtml).join('')
        : `<li class="manuscript-scene-empty">${escapeHtml(t('No comments yet. Select words and press Ctrl/Cmd+Alt+N.'))}</li>`);
      for (const box of list.querySelectorAll?.('textarea') || []) {
        const id = box.dataset.noteText || box.dataset.noteReplyText;
        const key = box.dataset.noteText ? `text:${id}` : `reply:${id}`;
        if (typing.has(key) && (!box.dataset.noteText || noteTimers.has(id))) box.value = typing.get(key);
        if (caret?.key === key) {
          box.focus?.();
          box.setSelectionRange?.(caret.start, caret.end);
        }
      }
    }

    // ------------------------------------------------------------------
    // Versions and the diff
    // ------------------------------------------------------------------

    function renderVersions() {
      const list = el(ids.versionsList);
      if (!list) return;
      const copies = view.chapter?.history || [];
      setHtml(list, copies.length ? copies.slice(0, 30).map(row => `<li class="ms-version">
          <span class="ms-version-stamp">${escapeHtml(formatStamp(row.stamp))} · ${escapeHtml(t('{count} bytes', { count: deviceNumber(Number(row.bytes)) }))}</span>
          <input type="text" maxlength="160" data-version-name="${escapeHtml(row.stamp)}" value="${escapeHtml(row.name || '')}" placeholder="Name this version" data-i18n-attrs="placeholder">
          <span class="ms-version-tools">
            <button type="button" class="btn btn-ghost btn-sm" data-version-compare="${escapeHtml(row.stamp)}" data-i18n="Compare">Compare</button>
            <button type="button" class="btn btn-ghost btn-sm" data-version-restore="${escapeHtml(row.stamp)}" data-i18n="Restore">Restore</button>
          </span>
        </li>`).join('') : '<li class="manuscript-scene-empty" data-i18n="No earlier versions yet.">No earlier versions yet.</li>');
    }

    async function nameVersion(stamp, name) {
      if (!view.chapter) return null;
      const result = await runCommand({ action: 'name_snapshot', book: view.bookId, chapter: view.chapter.chapter, stamp, name });
      if (result?.snapshot && view.chapter) {
        const row = (view.chapter.history || []).find(item => item.stamp === stamp);
        if (row) row.name = result.snapshot.name || '';
      }
      return result;
    }

    /* A saved copy's text by its stamp ('' is the chapter now), read once
       per comparison panel and kept while it stays open on this chapter. */
    const copyCache = new Map();
    async function versionText(stamp, control) {
      if (!stamp) return view.text;
      const key = `${view.bookId}/${view.chapter?.chapter}/${stamp}`;
      if (copyCache.has(key)) return copyCache.get(key);
      let result;
      try {
        result = await trackWork(
          () => api(manuscriptUrl(view.worldId, '/history', { book: view.bookId, chapter: view.chapter.chapter, stamp })),
          { control, notice: { title: t('Still reading the earlier copy'),
                               detail: t('The saved version is being read so the two can be compared.') } });
      } catch (error) {
        result = { ok: false, body: { error: error.message } };
      }
      if (!result.ok) {
        announceInteraction('failed', t('Version not available'), result.body?.error || t('The copy could not be read.'));
        return null;
      }
      const markdown = result.body.markdown || '';
      if (copyCache.size >= 8) copyCache.delete(copyCache.keys().next().value);
      copyCache.set(key, markdown);
      return markdown;
    }

    /* One saved copy against the chapter now: what Compare in Versions opens. */
    function openDiff(stamp, control = null) {
      if (!view.chapter || !stamp) return Promise.resolve(null);
      return compareVersions(stamp, '', control);
    }

    /* Any two versions of the chapter compared, `from` the earlier: each a
       saved copy's stamp, or '' for the chapter now. */
    async function compareVersions(from, to, control = null) {
      if (!view.chapter) return null;
      if (!await flush()) return null;
      const before = await versionText(from, control);
      const after = before === null ? null : await versionText(to, control);
      if (before === null || after === null) return null;
      diffData = { stamp: from || to, from, to, before, after, rows: diffMarkdown(before, after) };
      view.diffStamp = diffData.stamp;
      view.diffOpen = true;
      if (view.reading) await hub.setReading(false);
      if (view.insightsOpen) await hub.setInsightsOpen(false);
      if (view.outlineOpen) await hub.setOutlineOpen(false);
      renderDiffState();
      renderDiff();
      return diffData;
    }

    function setDiffOpen(flag) {
      view.diffOpen = Boolean(flag);
      if (!view.diffOpen) copyCache.clear();
      renderDiffState();
    }

    function renderDiffState() {
      const box = el(ids.diff);
      if (box) box.classList?.toggle?.('hidden', !view.diffOpen);
      el(ids.main)?.classList?.toggle?.('ms-diff-open', view.diffOpen);
      renderReadState();
    }

    function wordsHtml(ops, keep = null) {
      return ops.filter(([kind]) => !keep || kind === 'equal' || kind === keep).map(([kind, token]) => kind === 'equal' ? escapeHtml(token)
        : kind === 'delete' ? `<del>${escapeHtml(token)}</del>` : `<ins>${escapeHtml(token)}</ins>`).join('');
    }

    /* A version's name for the comparison: its given name and when it was
       saved, or "The chapter now". */
    function versionLabel(stamp) {
      if (!stamp) return t('The chapter now');
      const copy = (view.chapter?.history || []).find(row => row.stamp === stamp);
      return copy?.name ? `${copy.name} · ${formatStamp(stamp)}` : formatStamp(stamp);
    }

    /* Both pickers list the chapter now, then the named versions, then
       every other saved copy, newest first. */
    function renderDiffPickers() {
      const copies = view.chapter?.history || [];
      const named = copies.filter(row => row.name);
      const rest = copies.filter(row => !row.name).slice(0, 60);
      const option = (stamp, chosen) => `<option value="${escapeHtml(stamp)}"${stamp === chosen ? ' selected' : ''}>${escapeHtml(versionLabel(stamp))}</option>`;
      for (const [id, chosen] of [[ids.diffFrom, diffData.from], [ids.diffTo, diffData.to]]) {
        const picker = el(id);
        if (!picker) continue;
        // A chosen copy past the list's end still shows as chosen.
        const shown = new Set(['', ...copies.filter(row => row.name).map(row => row.stamp), ...rest.map(row => row.stamp)]);
        setHtml(picker, option('', chosen)
          + (named.length ? `<optgroup label="${escapeHtml(t('Named versions'))}">${named.map(row => option(row.stamp, chosen)).join('')}</optgroup>` : '')
          + (rest.length ? `<optgroup label="${escapeHtml(t('Saved copies'))}">${rest.map(row => option(row.stamp, chosen)).join('')}</optgroup>` : '')
          + (shown.has(chosen) ? '' : option(chosen, chosen)));
      }
      const side = el(ids.diffSide);
      side?.setAttribute?.('aria-pressed', view.diffSide ? 'true' : 'false');
      side?.classList?.toggle?.('active', Boolean(view.diffSide));
    }

    function renderDiff() {
      const body = el(ids.diffBody);
      const info = el(ids.diffInfo);
      if (!body || !diffData) return;
      renderDiffPickers();
      const removed = diffData.rows.filter(row => row.kind === 'delete').length;
      const added = diffData.rows.filter(row => row.kind === 'insert').length;
      const changed = diffData.rows.filter(row => row.kind === 'change').length;
      if (info) {
        info.textContent = t('{from} against {to} · {before} then, {after} after · {changed} changed, {removed} removed, {added} added', {
          from: versionLabel(diffData.from), to: versionLabel(diffData.to),
          before: formatWords(wordCount(diffData.before)), after: formatWords(wordCount(diffData.after)), changed, removed, added });
      }
      // The earlier wording can be put back only into the chapter now.
      const restorable = !diffData.to;
      const restore = (index, label, title) => (restorable
        ? `<button type="button" class="btn btn-ghost btn-sm" data-diff-restore="${index}" title="${escapeHtml(t(title))}">${escapeHtml(t(label))}</button>` : '');
      body.classList?.toggle?.('side', Boolean(view.diffSide));
      if (view.diffSide) {
        const cell = (html, kind) => `<div class="ms-diff-cell${kind ? ` ms-diff-${kind}` : ''}">${html}</div>`;
        const head = `<div class="ms-diff-row ms-diff-head">${cell(escapeHtml(versionLabel(diffData.from)))}${cell(escapeHtml(versionLabel(diffData.to)))}</div>`;
        const rows = diffData.rows.map((row, index) => {
          if (row.kind === 'equal') return `<div class="ms-diff-row">${cell(`<p>${escapeHtml(row.text)}</p>`, 'equal')}${cell(`<p>${escapeHtml(row.text)}</p>`, 'equal')}</div>`;
          if (row.kind === 'insert') return `<div class="ms-diff-row">${cell('', 'gap')}${cell(`<p><ins>${escapeHtml(row.text)}</ins></p>`, 'insert')}</div>`;
          if (row.kind === 'delete') {
            return `<div class="ms-diff-row">${cell(`<p><del>${escapeHtml(row.text)}</del></p>${restore(index, 'Restore paragraph', 'Put this paragraph back at the cursor')}`, 'delete')}${cell('', 'gap')}</div>`;
          }
          return `<div class="ms-diff-row">${cell(`<p>${wordsHtml(row.words, 'delete')}</p>${restore(index, 'Restore earlier wording', 'Put the earlier wording at the cursor')}`, 'change')}${cell(`<p>${wordsHtml(row.words, 'insert')}</p>`, 'change')}</div>`;
        }).join('');
        body.innerHTML = diffData.rows.length && (changed || removed || added)
          ? head + rows : `<p class="ms-insights-empty">${escapeHtml(t('No differences.'))}</p>`;
        return;
      }
      body.innerHTML = diffData.rows.map((row, index) => {
        if (row.kind === 'equal') return `<p class="ms-diff-equal">${escapeHtml(row.text)}</p>`;
        if (row.kind === 'insert') return `<p class="ms-diff-insert"><ins>${escapeHtml(row.text)}</ins></p>`;
        if (row.kind === 'delete') return `<div class="ms-diff-delete"><p><del>${escapeHtml(row.text)}</del></p>${restore(index, 'Restore paragraph', 'Put this paragraph back at the cursor')}</div>`;
        return `<div class="ms-diff-change"><p>${wordsHtml(row.words)}</p>${restore(index, 'Restore earlier wording', 'Put the earlier wording at the cursor')}</div>`;
      }).join('') || `<p class="ms-insights-empty">${escapeHtml(t('No differences.'))}</p>`;
    }

    async function restoreParagraph(index) {
      const row = diffData?.rows[Number(index)];
      if (!row || !view.chapter) return false;
      const text = row.kind === 'change' ? row.before : row.text;
      setDiffOpen(false);
      editor.surface?.insertText?.(`\n\n${text}\n\n`);
      announceInteraction('completed', t('Paragraph restored'), t('The earlier paragraph is at the cursor; the chapter will save as usual.'));
      return true;
    }

    // ------------------------------------------------------------------
    // Focus and sprints
    // ------------------------------------------------------------------

    /* Focus stays where it was clicked. Hiding the chapter column and the
       side panel widens the status line it sits on, which carried the
       toggle up to a panel's width to the right; the difference is taken
       back with a measured translate on its group, so whichever way the
       layout moves, the control does not. A resize lets it settle. */
    function holdInPlace(control, change) {
      const group = control?.closest?.('.write-status-views') || control;
      const before = group?.getBoundingClientRect?.();
      if (group?.style) group.style.translate = '';
      change();
      const after = group?.getBoundingClientRect?.();
      if (!before || !after || !group?.style) return;
      const dx = Math.round(before.left - after.left);
      const dy = Math.round(before.top - after.top);
      group.style.translate = dx || dy ? `${dx}px ${dy}px` : '';
    }

    function setFocus(flag) {
      const toggle = el(ids.focusToggle);
      holdInPlace(toggle, () => {
        view.focusMode = Boolean(flag);
        document.body?.classList?.toggle?.('manuscript-focus', view.focusMode);
      });
      if (toggle) {
        toggle.setAttribute?.('aria-pressed', view.focusMode ? 'true' : 'false');
        toggle.classList?.toggle?.('active', view.focusMode);
      }
      editor.surface?.refreshLenses?.();
      if (view.focusMode) editor.surface?.focus?.();
      return view.focusMode;
    }

    function focusActive() {
      return view.focusMode;
    }

    /* Full screen: Focus mode with the app's own bars hidden too, and the
       window full screen where the system allows it. Escape, the shortcut
       again or the corner button leaves it. */
    function setFullScreen(flag) {
      const on = Boolean(flag);
      view.fullScreen = on;
      if (on !== view.focusMode) setFocus(on);
      document.body?.classList?.toggle?.('manuscript-fullscreen', on);
      const toggle = el(ids.fullScreenToggle);
      toggle?.setAttribute?.('aria-pressed', on ? 'true' : 'false');
      toggle?.classList?.toggle?.('active', on);
      const leave = el(ids.fullScreenExit);
      if (leave) leave.hidden = !on;
      const page = document.documentElement;
      try {
        if (on && !document.fullscreenElement) page?.requestFullscreen?.()?.catch?.(() => {});
        else if (!on && document.fullscreenElement) document.exitFullscreen?.()?.catch?.(() => {});
      } catch (error) { /* the window stays as it is; the bars are hidden anyway */ }
      if (on) editor.surface?.focus?.();
      return on;
    }

    function onFullScreenChange() {
      if (!document.fullscreenElement && view.fullScreen) setFullScreen(false);
    }

    // ------------------------------------------------------------------
    // Session log
    // ------------------------------------------------------------------

    function renderSession() {
      const body = el(ids.sessionBody);
      if (!body) return;
      const books = view.manuscript?.books || [];
      const log = sessionLog(books, today(), {
        pending: view.bookId ? { book: view.bookId, words: view.todayWritten, hours: view.pendingHours } : null });
      const minutes = view.sitting.started
        ? Math.max(1, Math.round(((deps.now ? deps.now() : Date.now()) - view.sitting.started) / 60000)) : 0;
      const sitting = view.sitting.words
        ? t('This sitting: {words} words in {minutes} min', { words: deviceNumber(view.sitting.words), minutes })
        : t('Nothing written yet this sitting');
      const streak = log.streak ? t('{days}-day streak across every book', { days: log.streak }) : t('No streak yet: write today to start one');
      const heads = log.books.map(book => `<th scope="col">${escapeHtml(book.title)}</th>`).join('');
      const rows = log.days.map(day => `<tr${day.total ? '' : ' class="ms-session-quiet"'}><th scope="row">${escapeHtml(day.date)}</th>${
        day.books.map(words => `<td>${words ? deviceNumber(words) : '·'}</td>`).join('')}<td><strong>${deviceNumber(day.total)}</strong></td></tr>`).join('');
      const most = Math.max(1, ...log.hours);
      const busiest = log.hours.indexOf(Math.max(...log.hours));
      const bars = log.hours.map((words, hour) => `<span class="ms-session-hour" style="height:${words ? Math.max(4, Math.round((words / most) * 100)) : 0}%" title="${hour}:00 · ${deviceNumber(words)}"></span>`).join('');
      const clock = log.hours.some(Boolean)
        ? t('Most words are written at {hour}:00', { hour: busiest })
        : t('The clock fills in as you write');
      const goal = goals();
      const progress = goal.daily_words ? t('{done} of {goal} words today', {
        done: deviceNumber(Number(goal.log?.[today()] || 0) + view.todayWritten),
        goal: deviceNumber(goal.daily_words),
      }) : '';
      setHtml(body, `${progress ? '<strong>' + escapeHtml(progress) + '</strong>' : ''}<p class="ms-session-line" role="status">${escapeHtml(sitting)} · ${escapeHtml(streak)}</p>
        <h4>${escapeHtml(t('Words per day, by book'))}</h4>
        <div class="ms-session-table"><table><thead><tr><th scope="col">${escapeHtml(t('Day'))}</th>${heads}<th scope="col">${escapeHtml(t('Total'))}</th></tr></thead><tbody>${rows}</tbody></table></div>
        <h4>${escapeHtml(t('Time of day'))}</h4>
        <div class="ms-session-clock" role="img" aria-label="${escapeHtml(clock)}">${bars}</div>
        <div class="ms-session-clock-axis" aria-hidden="true"><span>0</span><span>6</span><span>12</span><span>18</span><span>23</span></div>
        <p class="ms-history-caption">${escapeHtml(clock)}</p>`);
    }

    function openSession() {
      const dialog = el(ids.sessionDialog);
      if (!dialog?.showModal) return false;
      renderSession();
      if (!dialog.open) dialog.showModal();
      return true;
    }

    function setDim(level) {
      view.dim = DIM_LEVELS.includes(level) ? level : 'off';
      try { globalThis.localStorage?.setItem?.(DIM_KEY, view.dim); } catch (error) { /* kept for this session */ }
      renderDim();
      hub.refreshLenses?.();
      return view.dim;
    }

    function dimActive() {
      return view.dim !== 'off';
    }

    function renderDim() {
      if (document.body?.dataset) document.body.dataset.manuscriptDim = view.dim;
      for (const input of document.querySelectorAll?.('input[name="manuscript-dim"]') || []) {
        input.checked = input.value === view.dim;
      }
    }

    async function startSprint() {
      if (!view.chapter) return null;
      if (view.sprint) { stopSprint(); return null; }
      const answer = await requestTextInput({
        title: t('Sprint'), initial: t('25 minutes, 500 words'), confirmLabel: t('Start'),
        description: t('Minutes and a word goal'),
      });
      if (!answer) return null;
      const numbers = String(answer).match(/\d+/g) || [];
      const minutes = Math.max(1, Math.min(180, Number(numbers[0]) || 25));
      const goal = Math.max(0, Number(numbers[1]) || 0);
      view.sprint = { endsAt: Date.now() + minutes * 60000, minutes, goal, startWords: wordCount(view.text), chapter: view.chapter.chapter };
      tickSprint();
      return view.sprint;
    }

    function stopSprint(finished = false) {
      const sprint = view.sprint;
      if (sprintTimer) { cancel(sprintTimer); sprintTimer = null; }
      view.sprint = null;
      renderSprint();
      if (sprint && finished) {
        const written = Math.max(0, wordCount(view.text) - sprint.startWords);
        announceInteraction('completed', t('Sprint over'), sprint.goal
          ? t('{words} in {minutes} minutes (goal {goal}).', { words: formatWords(written), minutes: sprint.minutes, goal: sprint.goal })
          : t('{words} in {minutes} minutes.', { words: formatWords(written), minutes: sprint.minutes }));
      }
    }

    function tickSprint() {
      if (!view.sprint) return;
      if (Date.now() >= view.sprint.endsAt) { stopSprint(true); return; }
      renderSprint();
      sprintTimer = schedule(tickSprint, 1000);
    }

    function renderSprint() {
      const status = el(ids.sprintStatus);
      const toggle = el(ids.sprintToggle);
      if (toggle) {
        toggle.textContent = view.sprint ? t('Stop sprint') : t('Sprint');
        toggle.classList?.toggle?.('active', Boolean(view.sprint));
        toggle.disabled = !view.chapter;
      }
      if (!status) return;
      if (!view.sprint) { status.textContent = ''; return; }
      const left = Math.max(0, view.sprint.endsAt - Date.now());
      const minutes = Math.floor(left / 60000);
      const seconds = Math.floor((left % 60000) / 1000);
      const written = Math.max(0, wordCount(view.text) - view.sprint.startWords);
      const clock = `${minutes}:${String(seconds).padStart(2, '0')}`;
      status.textContent = view.sprint.goal
        ? t('Sprint {clock} · {written} / {goal} words', { clock, written, goal: view.sprint.goal })
        : t('Sprint {clock} · {written} words', { clock, written });
    }

    // ------------------------------------------------------------------
    // Daily goal
    // ------------------------------------------------------------------

    function today() {
      return dayKey(new Date(deps.now ? deps.now() : Date.now()));
    }

    function goals() {
      return currentBook()?.goals || { daily_words: 0, log: {} };
    }

    /* Count the words the author adds, chapter by chapter, towards today. */
    function trackWords() {
      if (!view.chapter) return;
      const key = `${view.bookId}/${view.chapter.chapter}`;
      const count = wordCount(view.text);
      const previous = lastCount.has(key) ? lastCount.get(key) : count;
      lastCount.set(key, count);
      const delta = count - previous;
      if (delta <= 0) return;
      view.todayWritten += delta;
      const now = new Date(deps.now ? deps.now() : Date.now());
      view.pendingHours[now.getHours()] = (view.pendingHours[now.getHours()] || 0) + delta;
      if (!view.sitting.started) view.sitting.started = now.getTime();
      view.sitting.words += delta;
      renderGoal();
      if (goalTimer) cancel(goalTimer);
      goalTimer = schedule(() => { goalTimer = null; logToday(); }, GOAL_DEBOUNCE_MS);
    }

    function resetTracking() {
      if (!view.chapter) return;
      lastCount.set(`${view.bookId}/${view.chapter.chapter}`, wordCount(view.text));
      // The words still to log are one book's: another starts from none.
      const book = `${view.worldId}/${view.bookId}`;
      if (tallyFor === book) return;
      tallyFor = book;
      view.todayWritten = 0;
      view.pendingHours = {};
      renderGoal();
    }

    /* The day's words are logged to the book they were written in before the
       page turns to another chapter, book or world, or the app closes. */
    async function settleWords() {
      hub.settleCounts?.();
      if (goalTimer) {
        cancel(goalTimer);
        goalTimer = null;
        await logToday();
      } else {
        await logging;
      }
    }

    globalThis.CartoVoxClose?.drain('writing-stats', settleWords);

    function logToday() {
      logging = writeLog().finally(() => { logging = null; });
      return logging;
    }

    async function writeLog() {
      const book = currentBook();
      if (!book || !view.todayWritten) return null;
      const date = today();
      const stored = Number((goals().log || {})[date] || 0);
      const words = stored + view.todayWritten;
      const written = view.todayWritten;
      const hours = view.pendingHours;
      view.pendingHours = {};
      const result = await runCommand({ action: 'log_words', book: book.id, date, words, hours }, { announceError: false });
      if (result?.goals && currentBook()?.id === book.id) {
        currentBook().goals = result.goals;
        view.todayWritten = Math.max(0, view.todayWritten - written);
        renderGoal();
      } else {
        // Not saved: these words are still to add to the clock next time.
        for (const [hour, count] of Object.entries(hours)) view.pendingHours[hour] = (view.pendingHours[hour] || 0) + count;
      }
      if (el(ids.sessionDialog)?.open) renderSession();
      return result;
    }

    async function setDailyGoal(value) {
      const book = currentBook();
      if (!book) return null;
      const result = await runCommand({ action: 'set_goal', book: book.id, daily_words: Math.max(0, Math.floor(Number(value) || 0)) });
      renderGoal();
      return result;
    }

    /* The whole-book target and finish date save one field at a time. */
    async function setBookGoal(fields) {
      const book = currentBook();
      if (!book) return null;
      const command = { action: 'set_goal', book: book.id };
      if ('book_words' in fields) command.book_words = Math.max(0, Math.floor(Number(fields.book_words) || 0));
      if ('deadline' in fields) command.deadline = String(fields.deadline || '');
      if ('writing_days' in fields) command.writing_days = fields.writing_days;
      const result = await runCommand(command);
      renderGoal();
      return result;
    }

    /* The weekdays the author writes on, one box each, Monday first and
       named in the interface language. Unticking the last one is undone:
       a book always has a day to be written on. */
    function writingDays(current) {
      const days = Array.isArray(current?.writing_days) ? current.writing_days.map(Number) : [];
      return days.length ? days : [0, 1, 2, 3, 4, 5, 6];
    }

    function renderBookDays(book, current) {
      const boxes = el(ids.bookDaysList);
      if (!boxes) return;
      const language = globalThis.AtlasInterfaceLanguage?.language?.() || 'en';
      // The names are drawn again only when the interface language changes.
      if (boxes.dataset?.language !== language) {
        const names = new Intl.DateTimeFormat(language, { weekday: 'short', timeZone: 'UTC' });
        const long = new Intl.DateTimeFormat(language, { weekday: 'long', timeZone: 'UTC' });
        // 1 January 2024 was a Monday.
        const markup = Array.from({ length: 7 }, (_, day) => {
          const date = new Date(Date.UTC(2024, 0, 1 + day));
          return `<label class="ms-writing-day" title="${escapeHtml(long.format(date))}"><input type="checkbox" data-writing-day="${day}"><span>${escapeHtml(names.format(date))}</span></label>`;
        }).join('');
        setHtml(boxes, markup);
        if (boxes.dataset) boxes.dataset.language = language;
      }
      const chosen = new Set(writingDays(current));
      for (const box of boxes.querySelectorAll?.('[data-writing-day]') || []) {
        box.checked = chosen.has(Number(box.dataset.writingDay));
        box.disabled = !book;
      }
    }

    function onWritingDay(event) {
      const box = event?.target;
      const host = el(ids.bookDays);
      if (!box?.dataset || !('writingDay' in box.dataset) || !host) return;
      const days = [...host.querySelectorAll('[data-writing-day]')]
        .filter(item => item.checked).map(item => Number(item.dataset.writingDay));
      if (!days.length) { box.checked = true; return; }
      setBookGoal({ writing_days: days });
    }

    function renderBookPace(book, current) {
      const target = el(ids.bookTarget);
      const deadline = el(ids.bookDeadline);
      const line = el(ids.bookProgress);
      if (target) {
        target.disabled = !book;
        const chapters = Number(book?.target_words || 0);
        target.placeholder = chapters
          ? t('{words} from chapter targets', { words: deviceNumber(chapters) })
          : t('No book target');
        if (String(target.value ?? '') !== String(current.book_words || '')) target.value = current.book_words || '';
      }
      if (deadline) {
        deadline.disabled = !book;
        if (String(deadline.value ?? '') !== String(current.deadline || '')) deadline.value = current.deadline || '';
      }
      if (!line) return;
      renderBookDays(book, current);
      const pace = book ? bookPace({
        words: Number(book.words || 0) + view.todayWritten,
        target: current.book_words || book.target_words, deadline: current.deadline, today: today(),
        writingDays: writingDays(current),
      }) : null;
      if (!pace) { line.textContent = ''; return; }
      let text = t('{done} of {goal} words · {share}%', {
        done: deviceNumber(pace.done), goal: deviceNumber(pace.goal), share: pace.share });
      if (!pace.left) text += ` · ${t('target reached')}`;
      else if (pace.late) text += ` · ${t('the finish date has passed; {left} words to go', { left: deviceNumber(pace.left) })}`;
      else if (pace.noDays) text += ` · ${t('no writing day is left before the finish date; {left} words to go', { left: deviceNumber(pace.left) })}`;
      else if (pace.perDay && !pace.everyDay) {
        text += ` · ${t('{perDay} words a writing day to finish in {days} writing days', {
          perDay: deviceNumber(pace.perDay), days: deviceNumber(pace.days) })}`;
      } else if (pace.perDay) {
        text += ` · ${t('{perDay} words a day to finish in {days} days', {
          perDay: deviceNumber(pace.perDay), days: deviceNumber(pace.days) })}`;
      }
      line.textContent = text;
      line.style?.setProperty?.('--ms-book-share', `${pace.share}%`);
    }

    /* Thirty days of the goal log as bars: the days the goal was met are
       drawn in the accent, the rest in a quieter ink. */
    function renderHistory(current) {
      const host = el(ids.goalHistory);
      if (!host) return;
      const rows = historyDays(current.log || {}, today());
      rows[rows.length - 1].words += view.todayWritten;
      const most = Math.max(...rows.map(row => row.words));
      if (!most) { setHtml(host, ''); host.hidden = true; return; }
      host.hidden = false;
      const goal = Number(current.daily_words || 0);
      const written = rows.filter(row => row.words).length;
      const best = rows.reduce((top, row) => (row.words > top.words ? row : top), rows[0]);
      const bars = rows.map(row => {
        const height = row.words ? Math.max(6, Math.round((row.words / most) * 100)) : 0;
        const met = goal && row.words >= goal ? ' met' : '';
        return `<span class="ms-history-bar${met}" style="height:${height}%" title="${escapeHtml(row.date)}: ${deviceNumber(row.words)}"></span>`;
      }).join('');
      // One day is said as one day, not "on 1 days".
      const summary = t(written === 1 ? 'Last 30 days: {words} words on one day · best {best}'
        : 'Last 30 days: {words} words on {days} days · best {best}', {
        words: deviceNumber(rows.reduce((sum, row) => sum + row.words, 0)),
        days: written, best: deviceNumber(best.words) });
      const markup = `<div class="ms-history-bars" role="img" aria-label="${escapeHtml(summary)}">${bars}</div>`
        + `<p class="ms-history-caption">${escapeHtml(summary)}</p>`;
      setHtml(host, markup);
    }

    /* Days in a row the goal was met, back from today. A day off (a
       weekday the author does not write on) neither breaks the run nor
       adds to it, unless the goal was met on it anyway. */
    function streak(log, target, daysOn = [0, 1, 2, 3, 4, 5, 6]) {
      let days = 0;
      const on = new Set(daysOn);
      const date = new Date(deps.now ? deps.now() : Date.now());
      for (let step = 0; step < 400; step += 1) {
        const key = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, '0')}-${String(date.getDate()).padStart(2, '0')}`;
        const words = Number(log[key] || 0) + (step === 0 ? view.todayWritten : 0);
        const dayOff = !on.has((date.getDay() + 6) % 7);
        if (words >= Math.max(1, target)) days += 1;
        else if (dayOff) { /* a rest day: the run carries on past it */ }
        else if (step > 0 || words === 0) break;
        date.setDate(date.getDate() - 1);
      }
      return days;
    }

    function renderGoal() {
      const input = el(ids.goalWords);
      const progress = el(ids.goalProgress);
      const book = currentBook();
      const current = goals();
      if (input) {
        input.disabled = !book;
        if (String(input.value ?? '') !== String(current.daily_words || '')) input.value = current.daily_words || '';
      }
      if (!progress) return;
      if (!book) { progress.textContent = ''; return; }
      const done = Number((current.log || {})[today()] || 0) + view.todayWritten;
      const run = streak(current.log || {}, current.daily_words, writingDays(current));
      progress.textContent = current.daily_words
        ? t('{done} of {goal} words today', { done: deviceNumber(done), goal: deviceNumber(current.daily_words) })
          + (run ? ` · ${t('{count}-day streak', { count: run })}` : '')
        : t('{done} words today', { done: deviceNumber(done) })
          + (run > 1 ? ` · ${t('{count} days running', { count: run })}` : '');
      renderBookPace(book, current);
      renderHistory(current);
    }

    // ------------------------------------------------------------------
    // Shortcuts
    // ------------------------------------------------------------------

    function renderShortcuts() {
      const dialog = el(ids.shortcutsDialog);
      const body = dialog?.querySelector?.('[data-shortcuts]');
      // Built after the page's translation pass, so each line is translated here.
      if (!body) return;
      const term = (el('shortcut-query')?.value || '').trim().toLocaleLowerCase();
      const groups = [['Binder', [9]], ['Text', [0, 1, 3, 6, 7, 8, 12, 13, 14]], ['Panels', [2, 4, 5, 10, 11]]];
      body.innerHTML = groups.map(([name, indexes]) => {
        const heading = t(name);
        const rows = indexes.map(index => SHORTCUTS[index]).filter(([keys, what]) =>
          [heading, keys, t(what)].some(word => word.toLocaleLowerCase().includes(term)));
        return !rows.length ? '' : `<tr><th colspan="2">${escapeHtml(heading)}</th></tr>`
          + rows.map(([keys, what]) => `<tr><td><kbd>${escapeHtml(keys)}</kbd></td><td>${escapeHtml(t(what))}</td></tr>`).join('');
      }).join('') || `<tr><td>${escapeHtml(t('No results'))}</td></tr>`;
    }

    function openShortcuts() {
      const dialog = el(ids.shortcutsDialog);
      if (!dialog?.showModal) return false;
      const query = el('shortcut-query');
      if (query) query.value = '';
      renderShortcuts();
      dialog.showModal();
      query?.focus?.();
      return true;
    }

    /* Step to the next or previous scene, as the binder's arrows would; past
       the chapter's last scene the next chapter opens at its first, and
       before the first the previous chapter opens at its last. */
    async function stepScene(step) {
      const rows = hub.scenes?.() || [];
      const here = Math.max(0, rows.findIndex(row => row.id === view.sceneId));
      if (rows[here + step]) { hub.jumpToScene?.(here + step); return true; }
      const book = currentBook();
      const chapters = book?.chapters || [];
      const at = chapters.findIndex(row => row.file === view.chapter?.chapter);
      const next = chapters[at + step];
      if (!next || !await hub.openChapter?.(book.id, next.file)) return false;
      const opened = hub.scenes?.() || [];
      if (step < 0 && opened.length > 1) hub.jumpToScene?.(opened.length - 1);
      return true;
    }

    function typingInField(target) {
      // Form fields keep their native shortcuts: Cmd/Ctrl+F inside the
      // chapter-plan box or a note is the browser's find, not the book
      // search. The prose surface is contenteditable, not a field, so the
      // book shortcuts still work while writing.
      if (!target || target.nodeType !== 1 || typeof target.matches !== 'function') return false;
      return target.matches('input, textarea, select');
    }

    /* Escape leaves full screen before anything else reads it (an open
       dialog keeps its own Escape). */
    function onFullScreenKey(event) {
      if (event?.key !== 'Escape' || !view.fullScreen || document.querySelector?.('dialog[open]')) return;
      event.preventDefault?.();
      event.stopPropagation?.();
      setFullScreen(false);
    }

    function onShortcut(event) {
      if (event?.defaultPrevented || !view.chapter) return;
      if (typingInField(event.target)) return;
      const mod = event.metaKey || event.ctrlKey;
      if (!mod) return;
      const key = String(event.key || '').toLowerCase();
      if (event.altKey && (key === 'arrowdown' || key === 'arrowup')) {
        event.preventDefault?.();
        stepScene(key === 'arrowdown' ? 1 : -1);
        return;
      }
      if (key === 'f' && event.shiftKey) { event.preventDefault?.(); setFocus(!view.focusMode); return; }
      if (key === 'enter' && event.shiftKey) { event.preventDefault?.(); setFullScreen(!view.fullScreen); return; }
      if (key === 'f') { event.preventDefault?.(); setSideTab('search'); el(ids.bookSearch)?.focus?.(); return; }
      if (key === 'g') { event.preventDefault?.(); findNext(); return; }
      if (key === 'n' && event.altKey) { event.preventDefault?.(); addNote(); return; }
      if (key === '/') { event.preventDefault?.(); openShortcuts(); }
    }

    // ------------------------------------------------------------------
    // Wiring
    // ------------------------------------------------------------------

    function renderTools() {
      renderNotes();
      renderVersions();
      renderGoal();
      renderSprint();
      const focus = el(ids.focusToggle);
      if (focus) focus.disabled = !view.chapter;
      const full = el(ids.fullScreenToggle);
      if (full) full.disabled = !view.chapter;
      const note = el(ids.noteAdd);
      if (note) note.disabled = !view.chapter;
    }

    function bind() {
      listen(el(ids.findNext), 'click', () => { findNext(); });
      listen(el(ids.replaceOne), 'click', () => { replaceOne(); });
      listen(el(ids.replaceAll), 'click', () => { replaceAllInChapterWithOptions(); });
      listen(el(ids.replaceBook), 'click', () => { replaceInBook(); });
      listen(el(ids.replaceAccepted), 'click', () => { applyReplace(false); });
      listen(el(ids.replaceEvery), 'click', () => { applyReplace(true); });
      listen(el(ids.replaceCancel), 'click', () => { closeReplacePreview(); });
      listen(el(ids.replaceUndo), 'click', () => { undoReplace(); });
      listen(el(ids.replacePreviewList), 'change', event => {
        const box = event?.target;
        if (box?.dataset?.replaceIndex !== undefined) skipMatch(Number(box.dataset.replaceIndex), !box.checked);
      });
      for (const id of [ids.findCase, ids.findWhole, ids.findRegex]) {
        listen(el(id), 'change', () => { if (view.bookSearch) searchBook(); });
      }
      listen(el(ids.noteAdd), 'click', () => { addNote(); });
      listen(el(ids.notesList), 'input', event => {
        const box = event?.target;
        if (box?.dataset?.noteText) scheduleNoteSave(box.dataset.noteText, box.value);
      });
      listen(el(ids.notesList), 'change', event => {
        const target = event?.target;
        const id = target?.dataset?.noteRole || target?.dataset?.noteThread;
        if (id) saveThread(id);
      });
      listen(el(ids.notesList), 'click', event => {
        const go = event?.target?.closest?.('[data-note-go]');
        if (go) { editor.surface?.selectNote?.(go.dataset.noteGo); return; }
        const resolve = event?.target?.closest?.('[data-note-resolve]');
        if (resolve) { resolveNote(resolve.dataset.noteResolve, resolve.dataset.resolved !== 'false'); return; }
        const reply = event?.target?.closest?.('[data-note-reply]');
        if (reply) {
          const box = el(ids.notesList)?.querySelector?.(`[data-note-reply-text="${reply.dataset.noteReply}"]`);
          replyToNote(reply.dataset.noteReply, box?.value);
          return;
        }
        const unreply = event?.target?.closest?.('[data-note-reply-remove]');
        if (unreply) { removeReply(unreply.dataset.noteReplyRemove, unreply.dataset.reply); return; }
        const remove = event?.target?.closest?.('[data-note-delete]');
        if (remove) deleteNote(remove.dataset.noteDelete);
      });
      // Enter sends a reply; Shift+Enter starts a new line in it.
      listen(el(ids.notesList), 'keydown', event => {
        const box = event?.target;
        if (!box?.dataset?.noteReplyText || event.key !== 'Enter' || event.shiftKey || event.isComposing) return;
        event.preventDefault?.();
        replyToNote(box.dataset.noteReplyText, box.value);
      });
      listen(el(ids.versionsList), 'change', event => {
        const input = event?.target;
        if (input?.dataset?.versionName) nameVersion(input.dataset.versionName, input.value);
      });
      listen(el(ids.versionsList), 'click', event => {
        const compare = event?.target?.closest?.('[data-version-compare]');
        if (compare) { openDiff(compare.dataset.versionCompare, compare); return; }
        const restore = event?.target?.closest?.('[data-version-restore]');
        if (restore) hub.restoreHistory?.(restore.dataset.versionRestore);
      });
      listen(el(ids.diffClose), 'click', () => { setDiffOpen(false); });
      // Either side of the comparison is any saved copy or the chapter now.
      for (const id of [ids.diffFrom, ids.diffTo]) {
        listen(el(id), 'change', () => {
          compareVersions(el(ids.diffFrom)?.value || '', el(ids.diffTo)?.value || '', el(id));
        });
      }
      listen(el(ids.diffSide), 'click', () => {
        view.diffSide = !view.diffSide;
        renderDiff();
      });
      listen(el(ids.diffBody), 'click', event => {
        const button = event?.target?.closest?.('[data-diff-restore]');
        if (button) restoreParagraph(button.dataset.diffRestore);
      });
      listen(el(ids.focusToggle), 'click', () => { setFocus(!view.focusMode); });
      listen(el(ids.fullScreenToggle), 'click', () => { setFullScreen(!view.fullScreen); });
      listen(el(ids.fullScreenExit), 'click', () => { setFullScreen(false); });
      listen(document, 'fullscreenchange', onFullScreenChange);
      listen(document, 'keydown', onFullScreenKey, true);
      listen(el(ids.sessionOpen), 'click', () => { openSession(); });
      listen(el(ids.sessionClose), 'click', () => { el(ids.sessionDialog)?.close?.(); });
      for (const input of document.querySelectorAll?.('input[name="manuscript-dim"]') || []) {
        listen(input, 'change', () => { if (input.checked) setDim(input.value); });
      }
      listen(globalThis.window, 'resize', () => {
        const group = el(ids.focusToggle)?.closest?.('.write-status-views');
        if (group?.style) group.style.translate = '';
      });
      renderDim();
      listen(el(ids.sprintToggle), 'click', () => { startSprint(); });
      listen(el(ids.goalWords), 'change', event => { setDailyGoal(event?.target?.value); });
      listen(el(ids.bookTarget), 'change', event => { setBookGoal({ book_words: event?.target?.value }); });
      listen(el(ids.bookDeadline), 'change', event => { setBookGoal({ deadline: event?.target?.value }); });
      listen(el(ids.bookDays), 'change', onWritingDay);
      listen(el(ids.shortcutsOpen), 'click', () => { openShortcuts(); });
      listen(el('shortcut-query'), 'input', renderShortcuts);
      listen(el(ids.shortcutsDialog), 'close', () => editor.surface?.focus?.());
      listen(el(ids.shortcutsClose), 'click', () => { el(ids.shortcutsDialog)?.close?.(); });
      listen(document, 'keydown', onShortcut);
    }

    function dispose() {
      for (const timer of noteTimers.values()) cancel(timer);
      noteTimers = new Map();
      noteEdits.clear();
      if (goalTimer) { cancel(goalTimer); goalTimer = null; }
      if (sprintTimer) { cancel(sprintTimer); sprintTimer = null; }
      if (view.fullScreen) setFullScreen(false);
      if (view.focusMode) setFocus(false);
      lastCount = new Map();
    }

    const tools = {
      findPattern, findNext, replaceOne, replaceAllInChapterWithOptions, replaceInBook, adoptBookChapters,
      applyReplace, skipMatch, closeReplacePreview, undoReplace,
      addNote, deleteNote, saveNote, resolveNote, replyToNote, removeReply, renderNotes, liveCommentCount,
      renderVersions, nameVersion, openDiff, compareVersions, setDiffOpen, renderDiffState, diffMarkdown,
      setFocus, focusActive, setFullScreen, setDim, dimActive, startSprint, stopSprint, openSession, renderSession,
      trackWords, resetTracking, settleWords, setDailyGoal, setBookGoal, renderGoal, logToday,
      openShortcuts, renderTools, stepScene,
      bindTools: bind, disposeTools: dispose,
    };
    Object.assign(hub, tools);
    return tools;
  }

  return Object.freeze({ create, diffTokens, diffMarkdown, bookPace, historyDays, sessionLog, SHORTCUTS });
}));
