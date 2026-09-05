/* Manuscript: books and chapters written inside Atlas Studio.

   The chapter text lives in the world's codex vault as plain Markdown; this
   controller only reads and writes it through the manuscript routes. Saving
   is the trust boundary: every keystroke mirrors into a browser draft, an
   idle pause or Ctrl/Cmd+S saves against the version the author loaded, and a
   stale version answers with both texts rather than overwriting either.

   The writing surface is ProseMirror from the vendored editor kit when it
   loaded, with the Markdown round trip owned by the kit's schema; otherwise
   the plain textarea remains, so a broken vendor file degrades to phase 1
   rather than to no editor. Typing `[[` offers vault pages; a wiki link in
   the chapter opens that page in the world panel beside the text. The read
   view sets the whole book as pages, with the running header and page
   numbers the book's style asks for, and prints from there. */
(function attachAtlasManuscript(root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasManuscript = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function manuscriptModule() {
  'use strict';

  const DRAFT_PREFIX = 'atlasStudio.manuscriptDraft.v1:';
  const SELECTION_PREFIX = 'atlasStudio.manuscriptSelection.v1:';
  const SIDE_KEY = 'atlasStudio.manuscriptSide.v1';
  const AUTOSAVE_DELAY_MS = 1500;
  const LINK_MENU_LIMIT = 8;
  // `\w` stays ASCII in JavaScript even with the `u` flag, so spell out
  // letters, marks and digits; the server counts the same way.
  const WORD_RE = /[\p{L}\p{M}\p{N}]+(?:['’-][\p{L}\p{M}\p{N}]+)*/gu;
  // U+FFFC stands in for a leaf node (an existing link) when reading the
  // text before the cursor, so a query never crosses one.
  const LEAF = '￼';
  const LINK_QUERY_RE = /\[\[([^\[\]￼\n]*)$/;
  const LINK_CLOSE_RE = /\[\[([^\[\]￼\n]+)\]$/;
  const EMBED_RE = /!\[\[([^\]|\n]+)(?:\|([^\]\n]*))?\]\]/g;
  // The same shapes the server accepts as a figure: a whole-world sheet, a
  // plate, or a city plan. Anything else stays a link, never an image.
  const FIGURE_RE = /^(?:[0-9]{2}_[a-z0-9_]+|plates\/[A-Za-z0-9_.-]+|city_plans\/[A-Za-z0-9_.-]+)\.png$/;
  const STATUS_LABELS = Object.freeze({
    outline: 'Outline', draft: 'Draft', revising: 'Revising', done: 'Done',
  });
  /* Which vault pages come first for an empty or short query: the places a
     novelist links most, then the long tail of natural regions. */
  const KIND_PRIORITY = Object.freeze({
    realms: 0, cities: 1, places_of_power: 2, cultures: 3, religions: 4,
    novels: 5, '': 6, geography: 7, lands: 8,
  });
  const FONT_STACKS = Object.freeze({
    georgia: 'Georgia, "Iowan Old Style", "Times New Roman", serif',
    palatino: '"Palatino Linotype", Palatino, "Book Antiqua", "URW Palladio L", serif',
    baskerville: 'Baskerville, "Libre Baskerville", "Baskerville Old Face", Georgia, serif',
    times: '"Times New Roman", Times, "Liberation Serif", serif',
    charter: 'Charter, "Bitstream Charter", "Iowan Old Style", Georgia, serif',
    inter: '"Inter Variable", Inter, "Helvetica Neue", Arial, sans-serif',
    mono: '"Courier Prime", "Courier New", Courier, monospace',
  });
  const HEADING_STACKS = Object.freeze({
    display: 'var(--display)',
    serif: null,
    sans: '"Inter Variable", Inter, "Helvetica Neue", Arial, sans-serif',
  });
  const MEASURES = Object.freeze({ narrow: '560px', normal: '680px', wide: '820px', full: 'none' });
  const STYLE_DEFAULTS = Object.freeze({
    author: '', subtitle: '', font: 'georgia', heading_font: 'display', font_size: 17,
    line_height: '1.65', measure: 'normal', paragraphs: 'spaced', page_margin: 'normal', header: 'author-title',
    footer: 'page', page_size: 'letter', chapter_numbers: true,
  });
  /* Pages at CSS pixels: the same sizes the docx export names. */
  const PAGE_SIZES = Object.freeze({
    letter: { width: 816, height: 1056, label: 'US Letter' },
    a4: { width: 794, height: 1123, label: 'A4' },
    trade: { width: 576, height: 864, label: '6 × 9 in' },
  });
  const PAGE_MARGINS = Object.freeze({ narrow: 48, normal: 72, wide: 96 });
  const PAGE_BAND = 40;

  function wordCount(text) {
    const matches = String(text || '').match(WORD_RE);
    return matches ? matches.length : 0;
  }

  function draftKey(worldId, book, chapter) {
    return `${DRAFT_PREFIX}${worldId}/${book}/${chapter}`;
  }

  function formatWords(count) {
    return `${Number(count || 0).toLocaleString()} ${count === 1 ? 'word' : 'words'}`;
  }

  /* The `[[query` an author is in the middle of typing, if any. */
  function linkQueryBefore(text) {
    const match = LINK_QUERY_RE.exec(String(text || ''));
    if (!match) return null;
    return { query: match[1], length: match[0].length };
  }

  function kindRank(kind) {
    const rank = KIND_PRIORITY[String(kind || '')];
    return Number.isFinite(rank) ? rank : 6;
  }

  /* Vault pages matching a query: prefix matches first, then anywhere in the
     title, then by the kind an author reaches for most. */
  function filterLinkTargets(targets, query, limit = LINK_MENU_LIMIT) {
    const needle = String(query || '').trim().toLowerCase();
    const rows = [];
    for (const row of targets || []) {
      const title = String(row.title || '').toLowerCase();
      if (!title) continue;
      let score;
      if (!needle) score = 2;
      else if (title.startsWith(needle)) score = 0;
      else if (title.includes(needle)) score = 1;
      else continue;
      rows.push({ row, score });
    }
    rows.sort((a, b) => a.score - b.score
      || kindRank(a.row.kind) - kindRank(b.row.kind)
      || a.row.title.localeCompare(b.row.title));
    return rows.slice(0, limit).map(item => item.row);
  }

  /* Where a `[[target]]` points in the vault: a relative path first, then the
     bare page name the way Obsidian resolves it. */
  function resolveLinkTarget(targets, target) {
    // `[[page|alias]]` and `[[page#heading]]` both point at `page`.
    const wanted = String(target || '').split('|')[0].split('#')[0].trim();
    if (!wanted) return null;
    const lower = wanted.toLowerCase().replace(/\.md$/, '');
    const byPath = (targets || []).find(row => {
      const path = String(row.path || '').toLowerCase().replace(/\.md$/, '');
      return path === `codex/${lower}` || path === `codex/_generated/${lower}` || path === lower;
    });
    if (byPath) return byPath;
    const stem = lower.slice(lower.lastIndexOf('/') + 1);
    return (targets || []).find(row => String(row.title || '').toLowerCase() === stem) || null;
  }

  function encodePath(path) {
    return String(path || '').split('/').map(encodeURIComponent).join('/');
  }

  function isFigurePath(path) {
    return FIGURE_RE.test(String(path || '').trim());
  }

  function figureSrc(worldId, path) {
    if (!worldId || !isFigurePath(path)) return null;
    return `/api/worlds/${encodeURIComponent(worldId)}/file/${encodePath(String(path).trim())}`;
  }

  /* Book style as the CSS the editor and the read view share. */
  function styleToCss(style) {
    const merged = { ...STYLE_DEFAULTS, ...(style || {}) };
    const size = Math.min(26, Math.max(13, Number(merged.font_size) || 17));
    return {
      font: FONT_STACKS[merged.font] || FONT_STACKS.georgia,
      headingFont: HEADING_STACKS[merged.heading_font] === null
        ? (FONT_STACKS[merged.font] || FONT_STACKS.georgia)
        : (HEADING_STACKS[merged.heading_font] || HEADING_STACKS.display),
      size: `${size}px`,
      lineHeight: String(merged.line_height || '1.65'),
      measure: MEASURES[merged.measure] || MEASURES.normal,
      indent: merged.paragraphs === 'indent' || merged.paragraphs === 'both',
      gap: merged.paragraphs === 'spaced' || merged.paragraphs === 'both',
      pageMargin: PAGE_MARGINS[merged.page_margin] || PAGE_MARGINS.normal,
    };
  }

  /* Split a chapter's Markdown into text and the figures it embeds, so the
     read view can place images where `![[sheet.png|caption]]` stood. */
  function figureEmbeds(markdown) {
    const figures = [];
    const text = String(markdown || '').replace(EMBED_RE, (match, path, caption) => {
      const clean = String(path || '').trim();
      if (!isFigurePath(clean)) return match;
      figures.push({ path: clean, caption: String(caption || '').trim() });
      return `\n\n%%ATLASFIG${figures.length - 1}%%\n\n`;
    });
    return { text, figures };
  }

  /* Page breaks for measured blocks: each block is {top, bottom} in the
     flow; a block that would cross the page bottom starts the next page. A
     block taller than a page keeps its own page rather than being cut. */
  function paginate(blocks, bodyHeight) {
    const pages = [];
    let current = [];
    let pageTop = 0;
    blocks.forEach((block, index) => {
      const startsNew = current.length && (block.bottom - pageTop > bodyHeight);
      if (startsNew) {
        pages.push(current);
        current = [];
        pageTop = block.top;
      }
      current.push(index);
    });
    if (current.length) pages.push(current);
    return pages;
  }

  function chapterHeading(row, index, style) {
    const title = String(row?.title || '');
    if (!style?.chapter_numbers) return title;
    if (/^(chapter|prologue|epilogue)\b/i.test(title)) return title;
    return `Chapter ${index + 1}: ${title}`;
  }

  function create(context = {}) {
    const document = context.document || {};
    const state = context.state || {};
    const request = context.fetch;
    const storage = context.storage || null;
    const escapeHtml = context.escapeHtml || (value => String(value ?? ''));
    const requestTextInput = context.requestTextInput || (async () => null);
    const requestConfirmation = context.requestConfirmation || (async () => false);
    const announceInteraction = context.announceInteraction || (() => {});
    const renderMarkdown = context.renderMarkdown || null;
    const openCodexArticle = context.openCodexArticle || null;
    const openExternal = context.openExternal || (() => {});
    const switchTab = context.switchTab || (() => {});
    const printPage = context.print || (() => {});
    const editorKit = context.editorKit === undefined
      ? (typeof globalThis !== 'undefined' ? globalThis.AtlasEditorKit : null)
      : context.editorKit;
    const schedule = context.setTimeout
      || ((callback, delay) => globalThis.setTimeout(callback, delay));
    const cancel = context.clearTimeout
      || (timer => globalThis.clearTimeout(timer));
    const now = context.now || (() => Date.now());
    const autosaveDelay = Number.isFinite(context.autosaveDelay)
      ? context.autosaveDelay : AUTOSAVE_DELAY_MS;

    let initialized = false;
    let autosaveTimer = null;
    let loadSequence = 0;
    let sideSequence = 0;
    let readSequence = 0;
    const ownedListeners = [];

    /* What the author is looking at. `savedText` and `version` describe the
       last copy the server acknowledged; `text` is what the surface holds. */
    const view = {
      worldId: null,
      manuscript: null,
      bookId: null,
      chapter: null,
      text: '',
      savedText: '',
      version: null,
      saving: false,
      conflict: null,
      status: 'idle',
      statusDetail: '',
      linkTargets: null,
      linkTargetsWorld: null,
      figures: null,
      figuresWorld: null,
      sideOpen: false,
      sideTab: 'world',
      sidePage: null,
      sideQuery: '',
      checks: null,
      checksBusy: false,
      reading: false,
      readPages: 0,
    };

    /* The `[[` completion menu. `from` is the document position of `[[`. */
    const linkMenu = { open: false, query: '', from: 0, items: [], index: 0 };

    let surface = null;
    let surfaceText = '';

    function listen(target, type, handler, options) {
      if (!target || typeof target.addEventListener !== 'function') return;
      target.addEventListener(type, handler, options);
      ownedListeners.push({ target, type, handler, options });
    }

    function el(id) {
      return typeof document.getElementById === 'function'
        ? document.getElementById(id) : null;
    }

    const ids = Object.freeze({
      bookSelect: 'manuscript-book-select',
      newBook: 'manuscript-new-book',
      renameBook: 'manuscript-rename-book',
      deleteBook: 'manuscript-delete-book',
      bookWords: 'manuscript-book-words',
      chapterList: 'manuscript-chapter-list',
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
      read: 'manuscript-read',
      readClose: 'manuscript-read-close',
      readPrint: 'manuscript-read-print',
      readInfo: 'manuscript-read-info',
      readPages: 'manuscript-read-pages',
      linkMenu: 'manuscript-link-menu',
      sideToggle: 'manuscript-side-toggle',
      side: 'manuscript-side',
      sideTabs: 'manuscript-side-tabs',
      sideWorld: 'manuscript-side-world',
      sideStyle: 'manuscript-side-style',
      sideChecks: 'manuscript-side-checks',
      sideSearch: 'manuscript-side-search',
      sideResults: 'manuscript-side-results',
      sideArticle: 'manuscript-side-article',
      sideTitle: 'manuscript-side-title',
      sideKind: 'manuscript-side-kind',
      sideOpen: 'manuscript-side-open',
      sideBody: 'manuscript-side-body',
      sideEmpty: 'manuscript-side-empty',
      styleSizeValue: 'manuscript-style-size-value',
      checksRun: 'manuscript-checks-run',
      checksBody: 'manuscript-checks-body',
      main: 'manuscript-main',
    });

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
        /* A full or blocked storage must not stop the author writing. */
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
      const fallback = { open: true, tab: 'world' };
      if (!storage) return fallback;
      try {
        const raw = storage.getItem(SIDE_KEY);
        if (raw === null) return fallback;
        if (raw === 'open' || raw === 'closed') return { open: raw === 'open', tab: 'world' };
        const parsed = JSON.parse(raw);
        return {
          open: parsed?.open !== false,
          tab: ['world', 'style', 'checks'].includes(parsed?.tab) ? parsed.tab : 'world',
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

    // ------------------------------------------------------------------
    // Server
    // ------------------------------------------------------------------

    /* A non-JSON answer is almost always a server that predates this
       route: the page files reload from disk, the Python process does not.
       Name that rather than shrugging. */
    function describeTransportFailure(status) {
      if (status === 404) {
        return 'The running Atlas Studio server does not know the Manuscript routes. Restart Atlas Studio and try again.';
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

    function manuscriptUrl(worldId, suffix = '', params = null) {
      const base = `/api/worlds/${encodeURIComponent(worldId)}/manuscript${suffix}`;
      if (!params) return base;
      const query = Object.entries(params)
        .map(([key, value]) => `${encodeURIComponent(key)}=${encodeURIComponent(value)}`)
        .join('&');
      return `${base}?${query}`;
    }

    async function command(body, { keepalive = false } = {}) {
      const options = {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      };
      if (keepalive) options.keepalive = true;
      return api(manuscriptUrl(view.worldId), options);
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
    // Writing surface: ProseMirror when the kit loaded, else the textarea
    // ------------------------------------------------------------------

    function createTextareaSurface(textarea) {
      return {
        kind: 'textarea',
        getText: () => String(textarea?.value ?? ''),
        setText(text) { if (textarea && textarea.value !== text) textarea.value = text; },
        setReadOnly(flag) { if (textarea) textarea.readOnly = Boolean(flag); },
        focus() { textarea?.focus?.(); },
        insertText(text) {
          if (!textarea) return;
          const start = Number(textarea.selectionStart ?? textarea.value.length);
          const end = Number(textarea.selectionEnd ?? start);
          textarea.value = textarea.value.slice(0, start) + text + textarea.value.slice(end);
          textarea.selectionStart = textarea.selectionEnd = start + text.length;
          onInput({ target: textarea });
        },
        destroy() {},
      };
    }

    function textBeforeCursor(editorState) {
      const $from = editorState.selection.$from;
      return $from.parent.textBetween(0, $from.parentOffset, undefined, LEAF);
    }

    function createProseMirrorSurface(mount, textarea) {
      const kit = editorKit;
      const { schema } = kit;
      let readOnly = false;
      let text = '';
      let editorView = null;

      /* Word's rule, not ProseMirror's: a selection becomes bold unless all
         of it already is. Toggling a paragraph that holds one bold letter
         therefore bolds the paragraph rather than un-bolding the letter. */
      function toggleMarkLikeWord(markType) {
        return (editorState, dispatch) => {
          const { from, to, empty, $from } = editorState.selection;
          if (empty) return kit.toggleMark(markType)(editorState, dispatch);
          let hasText = false;
          let allMarked = true;
          editorState.doc.nodesBetween(from, to, node => {
            if (!node.isText) return;
            hasText = true;
            if (!markType.isInSet(node.marks)) allMarked = false;
          });
          if (!hasText) return kit.toggleMark(markType)(editorState, dispatch);
          if (dispatch) {
            const tr = allMarked
              ? editorState.tr.removeMark(from, to, markType)
              : editorState.tr.addMark(from, to, markType.create());
            dispatch(tr.scrollIntoView());
          }
          return true;
        };
      }

      function buildInputRules() {
        const rules = [
          kit.textblockTypeInputRule(/^(#{1,6})\s$/, schema.nodes.heading,
            match => ({ level: match[1].length })),
          kit.wrappingInputRule(/^\s*>\s$/, schema.nodes.blockquote),
          kit.wrappingInputRule(/^\s*([-+*])\s$/, schema.nodes.bullet_list),
          kit.wrappingInputRule(/^(\d+)\.\s$/, schema.nodes.ordered_list,
            match => ({ order: Number(match[1]) }),
            (match, node) => node.childCount + node.attrs.order === Number(match[1])),
          new kit.InputRule(/^(?:---|\*\*\*|\* \* \*)$/, (editorState, match, start, end) =>
            editorState.tr.replaceRangeWith(start, end, schema.nodes.horizontal_rule.create())),
        ];
        return kit.inputRules({ rules });
      }

      function buildKeymap() {
        return kit.keymap({
          'Mod-z': kit.undo,
          'Shift-Mod-z': kit.redo,
          'Mod-y': kit.redo,
          'Mod-b': toggleMarkLikeWord(schema.marks.strong),
          'Mod-i': toggleMarkLikeWord(schema.marks.em),
          'Mod-s': () => { flush(); return true; },
          Escape: () => { closeLinkMenu(); return true; },
          Enter: kit.chainCommands(kit.splitListItem(schema.nodes.list_item), kit.baseKeymap.Enter),
          Tab: kit.sinkListItem(schema.nodes.list_item),
          'Shift-Tab': kit.liftListItem(schema.nodes.list_item),
        });
      }

      /* Completion menu keys, the `]]` that closes a hand-typed link, and a
         click on a link opening its page. */
      const linkPlugin = new kit.Plugin({
        props: {
          handleKeyDown(editorViewRef, event) {
            if (!linkMenu.open) return false;
            const key = String(event.key || '');
            if (key === 'ArrowDown') { moveLinkMenu(1); event.preventDefault?.(); return true; }
            if (key === 'ArrowUp') { moveLinkMenu(-1); event.preventDefault?.(); return true; }
            if (key === 'Enter' || key === 'Tab') {
              if (linkMenu.items[linkMenu.index]) {
                acceptLinkItem(linkMenu.items[linkMenu.index]);
                event.preventDefault?.();
                return true;
              }
              return false;
            }
            if (key === 'Escape') { closeLinkMenu(); event.preventDefault?.(); return true; }
            return false;
          },
          handleTextInput(editorViewRef, from, to, typed) {
            if (typed !== ']') return false;
            const $from = editorViewRef.state.doc.resolve(from);
            const before = $from.parent.textBetween(0, $from.parentOffset, undefined, LEAF);
            const match = LINK_CLOSE_RE.exec(before);
            if (!match) return false;
            const split = kit.splitWikilink(match[1]);
            if (!split.target) return false;
            const start = from - match[0].length;
            const tr = editorViewRef.state.tr.replaceRangeWith(
              start, to, kit.wikilinkNode(split.target, split.alias));
            editorViewRef.dispatch(tr.setSelection(kit.TextSelection.create(tr.doc, start + 1)));
            closeLinkMenu();
            return true;
          },
          handleClickOn(editorViewRef, pos, node) {
            if (node?.type?.name !== 'wikilink') return false;
            openLinkTarget(node.attrs.target, { reveal: true });
            return true;
          },
        },
      });

      // The link plugin goes first so the menu owns Enter, Tab and the
      // arrows before the keymaps see them.
      const plugins = [
        linkPlugin,
        buildInputRules(),
        buildKeymap(),
        kit.keymap(kit.baseKeymap),
        kit.history(),
        kit.dropCursor(),
        kit.gapCursor(),
      ];

      function stateFor(markdown) {
        return kit.EditorState.create({ doc: kit.parseMarkdown(markdown), plugins });
      }

      /* A map embed is drawn as the map; any other embed stays a chip. */
      function embedView(node) {
        const target = String(node.attrs.target || '');
        const src = figureSrc(view.worldId, target);
        if (!src || typeof document.createElement !== 'function') {
          const chip = document.createElement('span');
          chip.className = 'manuscript-embed';
          chip.setAttribute('data-embed-target', target);
          chip.textContent = kit.wikilinkLabel(node.attrs);
          return { dom: chip };
        }
        const figure = document.createElement('figure');
        figure.className = 'manuscript-embed-figure';
        figure.setAttribute('data-embed-target', target);
        figure.contentEditable = 'false';
        const image = document.createElement('img');
        image.src = src;
        image.alt = node.attrs.alias || target;
        image.draggable = false;
        figure.appendChild(image);
        const caption = document.createElement('figcaption');
        caption.textContent = node.attrs.alias || kit.wikilinkLabel(node.attrs);
        figure.appendChild(caption);
        return { dom: figure };
      }

      editorView = new kit.EditorView(mount, {
        state: stateFor(''),
        editable: () => !readOnly,
        attributes: { class: 'manuscript-prose', spellcheck: 'true', 'aria-label': 'Chapter text' },
        nodeViews: { embed: node => embedView(node) },
        dispatchTransaction(tr) {
          const next = editorView.state.apply(tr);
          editorView.updateState(next);
          if (tr.docChanged) {
            text = kit.serializeMarkdown(next.doc);
            surfaceText = text;
            handleTextChange(text);
            keepCaretMidScreen();
          }
          syncLinkMenu();
        },
      });

      /* Typewriter scrolling: after a keystroke the line being written sits
         at the middle of the pane, never along its bottom edge. */
      function keepCaretMidScreen() {
        const pane = el(ids.pane);
        if (!pane || typeof editorView.coordsAtPos !== 'function'
            || typeof pane.getBoundingClientRect !== 'function') return;
        try {
          const coords = editorView.coordsAtPos(editorView.state.selection.head);
          const box = pane.getBoundingClientRect();
          const caretY = coords.top - box.top;
          const middle = pane.clientHeight / 2;
          const drift = caretY - middle;
          if (Math.abs(drift) > 24) pane.scrollTop = Math.max(0, pane.scrollTop + drift);
        } catch (error) { /* a position outside the view: leave the scroll alone */ }
      }
      if (textarea) textarea.classList?.add?.('hidden');
      mount.classList?.remove?.('hidden');
      listen(editorView.dom, 'blur', () => { closeLinkMenu(); flush(); });

      function syncLinkMenu() {
        const selection = editorView.state.selection;
        if (!selection.empty || !selection.$from.parent.isTextblock) { closeLinkMenu(); return; }
        const found = linkQueryBefore(textBeforeCursor(editorView.state));
        if (!found) { closeLinkMenu(); return; }
        openLinkMenu(found.query, selection.$from.pos - found.length);
      }

      return {
        kind: 'prosemirror',
        view: editorView,
        getText: () => text,
        setText(markdown) {
          if (markdown === text) return;
          text = markdown;
          editorView.updateState(stateFor(markdown));
          closeLinkMenu();
        },
        setReadOnly(flag) {
          readOnly = Boolean(flag);
          editorView.setProps({ editable: () => !readOnly });
        },
        focus() { editorView.focus(); },
        acceptLink(row, from) {
          const editorState = editorView.state;
          const to = editorState.selection.from;
          let tr = editorState.tr.replaceWith(from, to, kit.wikilinkNode(row.title));
          const end = Math.min(tr.doc.content.size, from + 3);
          const after = tr.doc.textBetween(from + 1, end, undefined, LEAF);
          if (after === ']]') tr = tr.delete(from + 1, from + 3);
          editorView.dispatch(tr.setSelection(kit.TextSelection.create(tr.doc, from + 1)));
          editorView.focus();
        },
        insertFigure(path, caption) {
          const editorState = editorView.state;
          const maker = typeof kit.embedNode === 'function' ? kit.embedNode : null;
          if (!maker) {
            const tr = editorState.tr.insertText(`![[${path}${caption ? '|' + caption : ''}]]`);
            editorView.dispatch(tr.scrollIntoView());
            editorView.focus();
            return;
          }
          const tr = editorState.tr.replaceSelectionWith(maker(path, caption || null), false);
          editorView.dispatch(tr.scrollIntoView());
          editorView.focus();
        },
        insertText(value) {
          editorView.dispatch(editorView.state.tr.insertText(value).scrollIntoView());
          editorView.focus();
        },
        command(name) {
          const commands = {
            bold: toggleMarkLikeWord(schema.marks.strong),
            italic: toggleMarkLikeWord(schema.marks.em),
            heading: kit.setBlockType(schema.nodes.heading, { level: 2 }),
            heading1: kit.setBlockType(schema.nodes.heading, { level: 1 }),
            heading3: kit.setBlockType(schema.nodes.heading, { level: 3 }),
            paragraph: kit.setBlockType(schema.nodes.paragraph),
            quote: kit.wrapIn(schema.nodes.blockquote),
            list: kit.wrapInList(schema.nodes.bullet_list),
            numbered: kit.wrapInList(schema.nodes.ordered_list),
            undo: kit.undo,
            redo: kit.redo,
            break: (editorState, dispatch) => {
              if (dispatch) {
                dispatch(editorState.tr.replaceSelectionWith(
                  schema.nodes.horizontal_rule.create()).scrollIntoView());
              }
              return true;
            },
            link: (editorState, dispatch) => {
              if (dispatch) dispatch(editorState.tr.insertText('[['));
              return true;
            },
          };
          const run = commands[name];
          if (!run) return false;
          const applied = run(editorView.state, editorView.dispatch, editorView);
          editorView.focus();
          return applied;
        },
        destroy() { editorView.destroy(); },
      };
    }

    function mountSurface() {
      if (surface) return surface;
      const textarea = el(ids.editor);
      const mount = el(ids.mount);
      if (editorKit && mount && typeof editorKit.EditorView === 'function') {
        try {
          surface = createProseMirrorSurface(mount, textarea);
        } catch (error) {
          surface = null;
          announceInteraction('unavailable', 'Rich editor unavailable',
            'The editor kit did not start; the plain text editor is in use.');
        }
      }
      if (!surface) surface = createTextareaSurface(textarea);
      const format = el(ids.format);
      if (format) format.classList?.toggle?.('hidden', surface.kind !== 'prosemirror');
      return surface;
    }

    function pushTextToSurface() {
      if (!surface) return;
      if (surfaceText === view.text) return;
      surfaceText = view.text;
      surface.setText(view.text);
    }

    // ------------------------------------------------------------------
    // `[[` completion
    // ------------------------------------------------------------------

    function openLinkMenu(query, from) {
      linkMenu.open = true;
      linkMenu.query = query;
      linkMenu.from = from;
      linkMenu.items = filterLinkTargets(view.linkTargets || [], query);
      linkMenu.index = Math.min(linkMenu.index, Math.max(0, linkMenu.items.length - 1));
      if (!view.linkTargets) {
        loadLinkTargets().then(() => {
          if (linkMenu.open) openLinkMenu(linkMenu.query, linkMenu.from);
        });
      }
      renderLinkMenu();
    }

    function closeLinkMenu() {
      if (!linkMenu.open) return;
      linkMenu.open = false;
      linkMenu.items = [];
      linkMenu.index = 0;
      renderLinkMenu();
    }

    function moveLinkMenu(step) {
      if (!linkMenu.items.length) return;
      linkMenu.index = (linkMenu.index + step + linkMenu.items.length) % linkMenu.items.length;
      renderLinkMenu();
    }

    function acceptLinkItem(row) {
      if (!row || !surface || surface.kind !== 'prosemirror') return;
      surface.acceptLink(row, linkMenu.from);
      closeLinkMenu();
    }

    function renderLinkMenu() {
      const menu = el(ids.linkMenu);
      if (!menu) return;
      if (!linkMenu.open || !surface || surface.kind !== 'prosemirror') {
        menu.classList?.add?.('hidden');
        menu.innerHTML = '';
        return;
      }
      const items = linkMenu.items;
      if (!items.length) {
        const loading = !view.linkTargets;
        menu.innerHTML = `<li class="manuscript-link-empty">${loading ? 'Looking up vault pages…'
          : (linkMenu.query ? `No vault page matches “${escapeHtml(linkMenu.query)}”. Type ]] to link it anyway.`
            : 'Type a name to search the vault.')}</li>`;
      } else {
        menu.innerHTML = items.map((row, index) =>
          `<li><button type="button" class="manuscript-link-item${index === linkMenu.index ? ' active' : ''}"
              data-index="${index}" role="option" aria-selected="${index === linkMenu.index}">
            <span class="manuscript-link-title">${escapeHtml(row.title)}</span>
            <span class="manuscript-link-kind">${escapeHtml(row.label || row.kind || '')}</span>
          </button></li>`).join('');
      }
      menu.classList?.remove?.('hidden');
      const pane = el(ids.pane);
      const editorView = surface.view;
      if (pane && editorView && typeof editorView.coordsAtPos === 'function'
          && typeof pane.getBoundingClientRect === 'function') {
        try {
          const coords = editorView.coordsAtPos(
            Math.min(linkMenu.from + 2, editorView.state.doc.content.size));
          const box = pane.getBoundingClientRect();
          menu.style.left = `${Math.max(8, coords.left - box.left)}px`;
          menu.style.top = `${coords.bottom - box.top + pane.scrollTop + 6}px`;
        } catch (error) { /* keep the last position */ }
      }
    }

    // ------------------------------------------------------------------
    // Figures
    // ------------------------------------------------------------------

    function renderFigures() {
      const select = el(ids.figure);
      if (!select) return;
      const rows = view.figures || [];
      select.innerHTML = '<option value="">Insert map…</option>' + rows.map(row =>
        `<option value="${escapeHtml(row.path)}">${escapeHtml(row.label)} · ${escapeHtml(row.kind)}</option>`).join('');
      select.disabled = rows.length === 0;
    }

    function insertFigure(path) {
      if (!view.chapter || !surface || !isFigurePath(path)) return;
      const row = (view.figures || []).find(item => item.path === path);
      const caption = row ? row.label : '';
      if (surface.kind === 'prosemirror') surface.insertFigure(path, caption);
      else surface.insertText(`![[${path}${caption ? '|' + caption : ''}]]`);
    }

    // ------------------------------------------------------------------
    // Book style
    // ------------------------------------------------------------------

    function applyStyle() {
      const main = el(ids.main);
      if (!main || !main.style) return;
      const css = styleToCss(currentStyle());
      main.style.setProperty('--ms-font', css.font);
      main.style.setProperty('--ms-heading-font', css.headingFont);
      main.style.setProperty('--ms-size', css.size);
      main.style.setProperty('--ms-line', css.lineHeight);
      main.style.setProperty('--ms-measure', css.measure);
      main.classList?.toggle?.('ms-indent', css.indent);
      main.classList?.toggle?.('ms-gap', css.gap);
    }

    async function setBookStyle(updates) {
      const book = currentBook();
      if (!book) return null;
      const result = await runCommand({ action: 'set_style', book: book.id, style: updates });
      applyStyle();
      renderStyleForm();
      if (view.reading) buildReadView();
      return result;
    }

    function renderStyleForm() {
      const section = el(ids.sideStyle);
      if (!section || typeof section.querySelectorAll !== 'function') return;
      const style = currentStyle();
      const book = currentBook();
      section.querySelectorAll('[data-style-key]').forEach(control => {
        const key = control.dataset.styleKey;
        control.disabled = !book;
        if (control.type === 'checkbox') control.checked = Boolean(style[key]);
        else if (String(control.value) !== String(style[key] ?? '')) control.value = style[key] ?? '';
      });
      const sizeValue = el(ids.styleSizeValue);
      if (sizeValue) sizeValue.textContent = `${style.font_size}px`;
    }

    // ------------------------------------------------------------------
    // Read view
    // ------------------------------------------------------------------

    function setReading(flag) {
      view.reading = Boolean(flag);
      if (view.reading) {
        flush();
        buildReadView();
      }
      renderReadState();
    }

    function renderReadState() {
      const body = el(ids.body);
      const read = el(ids.read);
      const toggle = el(ids.readToggle);
      const format = el(ids.format);
      if (body) body.classList?.toggle?.('hidden', view.reading);
      if (read) read.classList?.toggle?.('hidden', !view.reading);
      if (format && surface) format.classList?.toggle?.('hidden', view.reading || surface.kind !== 'prosemirror');
      if (toggle) {
        toggle.setAttribute?.('aria-pressed', view.reading ? 'true' : 'false');
        toggle.classList?.toggle?.('active', view.reading);
        toggle.textContent = view.reading ? 'Write' : 'Read';
      }
    }

    async function chapterTexts(book) {
      const texts = [];
      for (const row of book.chapters) {
        if (view.chapter && view.chapter.chapter === row.file) {
          texts.push(view.text);
          continue;
        }
        let markdown = '';
        try {
          const result = await api(manuscriptUrl(view.worldId, '/chapter', {
            book: book.id, chapter: row.file,
          }));
          if (result.ok) markdown = result.body.markdown || '';
        } catch (error) { /* an unreadable chapter prints empty */ }
        texts.push(markdown);
      }
      return texts;
    }

    function headerTexts(style, book, chapterTitle) {
      const author = style.author || '';
      const title = book.title || '';
      switch (style.header) {
        case 'author': return [author, ''];
        case 'title': return ['', title];
        case 'chapter': return [title, chapterTitle];
        case 'none': return ['', ''];
        default: return [author, title];
      }
    }

    function footerText(style, book, number) {
      if (style.footer === 'none') return '';
      if (style.footer === 'page-title') return `${book.title} · ${number}`;
      return String(number);
    }

    function blockElements(container, markdown, figures) {
      const blocks = [];
      const children = Array.from(container.childNodes || []);
      for (const node of children) {
        if (node.nodeType === 3) {
          if (!String(node.textContent || '').trim()) continue;
          const wrapper = document.createElement('p');
          wrapper.textContent = node.textContent;
          blocks.push(wrapper);
          continue;
        }
        const match = /^%%ATLASFIG(\d+)%%$/.exec(String(node.textContent || '').trim());
        if (match && figures[Number(match[1])]) {
          const figure = figures[Number(match[1])];
          const element = document.createElement('figure');
          element.className = 'manuscript-page-figure';
          const image = document.createElement('img');
          image.src = figureSrc(view.worldId, figure.path);
          image.alt = figure.caption || figure.path;
          image.loading = 'eager';
          element.appendChild(image);
          if (figure.caption) {
            const caption = document.createElement('figcaption');
            caption.textContent = figure.caption;
            element.appendChild(caption);
          }
          blocks.push(element);
          continue;
        }
        blocks.push(node);
      }
      return blocks;
    }

    async function buildReadView() {
      const book = currentBook();
      const pagesHost = el(ids.readPages);
      const info = el(ids.readInfo);
      if (!book || !pagesHost || typeof document.createElement !== 'function') return;
      const sequence = ++readSequence;
      if (info) info.textContent = 'Setting the book…';
      const style = currentStyle();
      const size = PAGE_SIZES[style.page_size] || PAGE_SIZES.letter;
      const css = styleToCss(style);
      const texts = await chapterTexts(book);
      if (sequence !== readSequence) return;
      pagesHost.replaceChildren();
      pagesHost.style.setProperty('--ms-page-width', `${size.width}px`);
      pagesHost.style.setProperty('--ms-page-height', `${size.height}px`);
      const pageMargin = css.pageMargin;
      pagesHost.style.setProperty('--ms-page-margin', `${pageMargin}px`);
      pagesHost.style.setProperty('--ms-page-band', `${PAGE_BAND}px`);
      const bodyWidth = size.width - 2 * pageMargin;
      const bodyHeight = size.height - 2 * pageMargin - 2 * PAGE_BAND;

      const measure = document.createElement('div');
      measure.className = 'manuscript-page-body manuscript-page-measure';
      measure.style.width = `${bodyWidth}px`;
      pagesHost.appendChild(measure);

      const entries = [];
      book.chapters.forEach((row, index) => {
        const heading = document.createElement('h2');
        heading.className = 'manuscript-page-chapter';
        heading.textContent = chapterHeading(row, index, style);
        entries.push({ node: heading, chapterStart: true, chapterTitle: heading.textContent });
        const { text, figures } = figureEmbeds(texts[index] || '');
        const container = document.createElement('div');
        if (typeof renderMarkdown === 'function') {
          try { renderMarkdown(container, text); } catch (error) { container.textContent = text; }
        } else {
          for (const paragraph of text.split(/\n\s*\n/)) {
            if (!paragraph.trim()) continue;
            const p = document.createElement('p');
            p.textContent = paragraph;
            container.appendChild(p);
          }
        }
        for (const node of blockElements(container, text, figures)) {
          entries.push({ node, chapterStart: false, chapterTitle: heading.textContent });
        }
      });
      for (const entry of entries) measure.appendChild(entry.node);

      const positions = entries.map(entry => {
        const top = Number(entry.node.offsetTop) || 0;
        const height = Number(entry.node.offsetHeight) || 0;
        return { top, bottom: top + height };
      });
      // Chapters open on a fresh page: give each chapter its own flow.
      const pages = [];
      let run = [];
      let runStart = 0;
      entries.forEach((entry, index) => {
        if (entry.chapterStart && run.length) {
          const offset = positions[runStart].top;
          const local = run.map(i => ({ top: positions[i].top - offset, bottom: positions[i].bottom - offset }));
          for (const page of paginate(local, bodyHeight)) pages.push(page.map(i => run[i]));
          run = [];
          runStart = index;
        }
        if (!run.length) runStart = index;
        run.push(index);
      });
      if (run.length) {
        const offset = positions[runStart].top;
        const local = run.map(i => ({ top: positions[i].top - offset, bottom: positions[i].bottom - offset }));
        for (const page of paginate(local, bodyHeight)) pages.push(page.map(i => run[i]));
      }

      pagesHost.replaceChildren();
      let number = 0;
      const hasTitlePage = Boolean(book.title);
      if (hasTitlePage) {
        const page = document.createElement('article');
        page.className = 'manuscript-page manuscript-page-title';
        const title = document.createElement('h1');
        title.textContent = book.title;
        page.appendChild(title);
        if (style.subtitle) {
          const subtitle = document.createElement('p');
          subtitle.className = 'manuscript-page-subtitle';
          subtitle.textContent = style.subtitle;
          page.appendChild(subtitle);
        }
        if (style.author) {
          const author = document.createElement('p');
          author.className = 'manuscript-page-author';
          author.textContent = style.author;
          page.appendChild(author);
        }
        pagesHost.appendChild(page);
      }
      for (const page of pages) {
        number += 1;
        const article = document.createElement('article');
        article.className = 'manuscript-page';
        const chapterTitle = entries[page[0]].chapterTitle;
        const [left, right] = headerTexts(style, book, chapterTitle);
        const header = document.createElement('header');
        header.className = 'manuscript-page-header';
        const leftSpan = document.createElement('span');
        leftSpan.textContent = left;
        const rightSpan = document.createElement('span');
        rightSpan.textContent = right;
        header.append(leftSpan, rightSpan);
        const body = document.createElement('div');
        body.className = 'manuscript-page-body';
        for (const index of page) body.appendChild(entries[index].node);
        const footer = document.createElement('footer');
        footer.className = 'manuscript-page-footer';
        footer.textContent = footerText(style, book, number);
        if (entries[page[0]].chapterStart) article.dataset.chapter = book.chapters[
          entries.slice(0, page[0] + 1).filter(entry => entry.chapterStart).length - 1]?.file || '';
        article.append(header, body, footer);
        pagesHost.appendChild(article);
      }
      view.readPages = number;
      if (info) {
        info.textContent = `${book.chapters.length} chapter${book.chapters.length === 1 ? '' : 's'} · ${number} page${number === 1 ? '' : 's'} · ${size.label} · ${formatWords(book.chapters.reduce((sum, row, index) => sum + wordCount(texts[index] || ''), 0))}`;
      }
      if (css) pagesHost.dataset.font = style.font;
    }

    function scrollReadToChapter(file) {
      const pagesHost = el(ids.readPages);
      if (!pagesHost || typeof pagesHost.querySelector !== 'function') return;
      const page = pagesHost.querySelector(`[data-chapter="${CSS?.escape ? CSS.escape(file) : file}"]`);
      page?.scrollIntoView?.({ block: 'start', behavior: 'smooth' });
    }

    function printBook() {
      const bodyElement = document.body;
      bodyElement?.classList?.add?.('manuscript-printing');
      const done = () => bodyElement?.classList?.remove?.('manuscript-printing');
      if (context.window?.addEventListener) {
        context.window.addEventListener('afterprint', done, { once: true });
      }
      try { printPage(); } finally { schedule(done, 4000); }
    }

    // ------------------------------------------------------------------
    // World panel
    // ------------------------------------------------------------------

    function setSideOpen(open, { remember = true } = {}) {
      view.sideOpen = Boolean(open);
      if (remember) rememberSide();
      renderSide();
    }

    function setSideTab(tab) {
      if (!['world', 'style', 'checks'].includes(tab)) return;
      view.sideTab = tab;
      if (!view.sideOpen) view.sideOpen = true;
      rememberSide();
      renderSide();
    }

    async function openLinkTarget(target, { reveal = false } = {}) {
      if (!view.worldId) return null;
      const sequence = ++sideSequence;
      if (reveal) {
        view.sideTab = 'world';
        if (!view.sideOpen) view.sideOpen = true;
        rememberSide();
        renderSide();
      }
      const targets = await loadLinkTargets();
      if (sequence !== sideSequence) return null;
      const row = resolveLinkTarget(targets, target);
      if (!row) {
        view.sidePage = { title: String(target || ''), missing: true, markdown: '', kind: '', label: '' };
        renderSide();
        return view.sidePage;
      }
      view.sidePage = { ...row, loading: true, markdown: '' };
      renderSide();
      let markdown = '';
      let failed = false;
      try {
        const response = await request(
          `/api/worlds/${encodeURIComponent(view.worldId)}/file/${encodePath(row.path)}`);
        if (!response.ok) failed = true;
        else markdown = await response.text();
      } catch (error) {
        failed = true;
      }
      if (sequence !== sideSequence) return null;
      view.sidePage = { ...row, markdown, failed };
      renderSide();
      return view.sidePage;
    }

    async function runChecks() {
      const book = currentBook();
      if (!book || view.checksBusy) return null;
      await flush();
      view.checksBusy = true;
      renderChecks();
      let result;
      try {
        result = await api(manuscriptUrl(view.worldId, '/continuity', { book: book.id }));
      } catch (error) {
        result = { ok: false, status: 0, body: { error: error.message } };
      }
      view.checksBusy = false;
      if (!result.ok) {
        announceInteraction('failed', 'Checks did not run', result.body?.error || 'The report could not be built.');
        renderChecks();
        return null;
      }
      view.checks = result.body;
      renderChecks();
      return view.checks;
    }

    function renderChecks() {
      const body = el(ids.checksBody);
      const run = el(ids.checksRun);
      const book = currentBook();
      if (run) {
        run.disabled = !book || view.checksBusy;
        run.textContent = view.checksBusy ? 'Checking…' : 'Run checks';
      }
      if (!body) return;
      const report = view.checks;
      if (!report || report.book !== book?.id) {
        body.innerHTML = `<p class="manuscript-checks-note">${book
          ? 'Finds wiki links with no vault page, names the world has never heard of, and chapters short of their target.'
          : 'Open a book to check it.'}</p>`;
        return;
      }
      const totals = report.totals || {};
      const parts = [];
      parts.push(`<p class="manuscript-checks-summary">${escapeHtml(String(report.known_names || 0))} known names in this world · `
        + `${totals.unresolved_links || 0} unresolved link${totals.unresolved_links === 1 ? '' : 's'} · `
        + `${totals.unknown_names || 0} unknown name${totals.unknown_names === 1 ? '' : 's'} · `
        + `${totals.below_target || 0} chapter${totals.below_target === 1 ? '' : 's'} below target</p>`);
      for (const chapter of report.chapters || []) {
        const issues = (chapter.unresolved_links?.length || 0) + (chapter.unknown_names?.length || 0) + (chapter.below_target ? 1 : 0);
        parts.push(`<section class="manuscript-checks-chapter">
          <h4><button type="button" class="manuscript-checks-open" data-open-chapter="${escapeHtml(chapter.file)}">${escapeHtml(chapter.title)}</button>
            <span>${issues ? `${issues} to look at` : 'clear'}</span></h4>`);
        if (chapter.below_target) {
          parts.push(`<p class="manuscript-checks-item">${formatWords(chapter.words)} of a ${Number(chapter.target_words).toLocaleString()}-word target.</p>`);
        }
        for (const link of chapter.unresolved_links || []) {
          parts.push(`<p class="manuscript-checks-item"><span class="manuscript-wikilink">${escapeHtml(link.target)}</span> ${link.kind === 'figure' ? 'is not a map or plan of this world.' : 'has no page in the vault.'}</p>`);
        }
        if (chapter.unknown_names?.length) {
          parts.push(`<p class="manuscript-checks-item">Not in the world: ${chapter.unknown_names.map(row =>
            `<b>${escapeHtml(row.name)}</b>${row.count > 1 ? ` ×${row.count}` : ''}`).join(', ')}</p>`);
        }
        parts.push('</section>');
      }
      if (report.recurring_unknown?.length) {
        parts.push(`<p class="manuscript-checks-note">Recurring across chapters: ${report.recurring_unknown.slice(0, 12).map(row =>
          `<b>${escapeHtml(row.name)}</b>`).join(', ')}. A name that recurs is probably a character; give it a vault page so the world remembers it.</p>`);
      }
      body.innerHTML = parts.join('');
    }

    function renderSide() {
      const main = el(ids.main);
      const side = el(ids.side);
      const toggle = el(ids.sideToggle);
      if (main) main.classList?.toggle?.('side-open', view.sideOpen);
      if (side) side.classList?.toggle?.('hidden', !view.sideOpen);
      if (toggle) {
        toggle.setAttribute?.('aria-pressed', view.sideOpen ? 'true' : 'false');
        toggle.classList?.toggle?.('active', view.sideOpen);
      }
      if (!view.sideOpen) return;
      const tabs = el(ids.sideTabs);
      if (tabs && typeof tabs.querySelectorAll === 'function') {
        tabs.querySelectorAll('[data-side-tab]').forEach(button => {
          const active = button.dataset.sideTab === view.sideTab;
          button.classList.toggle('active', active);
          button.setAttribute('aria-selected', active ? 'true' : 'false');
        });
      }
      for (const [tab, id] of [['world', ids.sideWorld], ['style', ids.sideStyle], ['checks', ids.sideChecks]]) {
        const section = el(id);
        if (section) section.classList?.toggle?.('hidden', view.sideTab !== tab);
      }
      renderStyleForm();
      renderChecks();
      const results = el(ids.sideResults);
      if (results) {
        const query = view.sideQuery.trim();
        if (!query) {
          results.innerHTML = '';
        } else if (!view.linkTargets) {
          results.innerHTML = '<li class="manuscript-link-empty">Looking up vault pages…</li>';
          loadLinkTargets().then(() => renderSide());
        } else {
          const rows = filterLinkTargets(view.linkTargets, query, 12);
          results.innerHTML = rows.length ? rows.map(row =>
            `<li><button type="button" class="manuscript-link-item" data-path="${escapeHtml(row.path)}" data-title="${escapeHtml(row.title)}">
              <span class="manuscript-link-title">${escapeHtml(row.title)}</span>
              <span class="manuscript-link-kind">${escapeHtml(row.label || '')}</span>
            </button></li>`).join('')
            : `<li class="manuscript-link-empty">No vault page matches “${escapeHtml(query)}”.</li>`;
        }
      }
      const article = el(ids.sideArticle);
      const empty = el(ids.sideEmpty);
      const page = view.sidePage;
      if (article) article.classList?.toggle?.('hidden', !page);
      if (empty) empty.classList?.toggle?.('hidden', Boolean(page));
      if (!page) return;
      const title = el(ids.sideTitle);
      if (title) title.textContent = page.title;
      const kind = el(ids.sideKind);
      if (kind) {
        kind.textContent = page.missing ? 'No page in the vault yet'
          : page.loading ? 'Loading…'
            : page.failed ? 'The page could not be read'
              : (page.label || 'Page');
      }
      const open = el(ids.sideOpen);
      if (open) open.disabled = Boolean(page.missing || page.loading || page.failed);
      const body = el(ids.sideBody);
      if (!body) return;
      if (page.missing) {
        body.textContent = 'Nothing in the codex answers to this name. The link still saves as written; a page with this name in the vault will resolve it.';
        return;
      }
      if (page.loading || page.failed) {
        body.textContent = '';
        return;
      }
      if (typeof renderMarkdown === 'function') {
        try {
          renderMarkdown(body, page.markdown);
          return;
        } catch (error) { /* fall through to plain text */ }
      }
      body.textContent = page.markdown;
    }

    // ------------------------------------------------------------------
    // Loading
    // ------------------------------------------------------------------

    async function load(options = {}) {
      const worldId = state.activeWorldId || null;
      const sequence = ++loadSequence;
      if (view.worldId && view.worldId !== worldId) await flush();
      if (view.worldId !== worldId) {
        forgetLinkTargets();
        view.figures = null;
        view.figuresWorld = null;
        view.sidePage = null;
        view.sideQuery = '';
        view.checks = null;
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
      closeLinkMenu();
      view.chapter = null;
      view.text = '';
      view.savedText = '';
      view.version = null;
      view.conflict = null;
      view.status = 'idle';
      view.statusDetail = '';
    }

    async function openChapter(bookId, chapterId) {
      if (view.chapter && (view.chapter.chapter !== chapterId || view.bookId !== bookId)) {
        await flush();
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

    async function save({ reason = 'manual', force = false, keepalive = false } = {}) {
      if (!view.chapter || !view.worldId) return null;
      if (!isDirty() && !force) {
        if (view.status !== 'conflict') setStatus('saved');
        return null;
      }
      if (view.saving) return null;
      if (view.conflict && !force) return null;
      const bookId = view.bookId;
      const chapterId = view.chapter.chapter;
      const text = view.text;
      const baseVersion = force ? (view.conflict?.version || view.version) : view.version;
      view.saving = true;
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
      view.saving = false;
      const stillOpen = view.chapter && view.chapter.chapter === chapterId
        && view.bookId === bookId && view.worldId;
      if (result.ok) {
        const saved = result.body.saved || {};
        if (stillOpen) {
          view.savedText = text;
          view.version = saved.version || view.version;
          view.conflict = null;
          view.chapter.updated_at = saved.updated_at || view.chapter.updated_at;
          applyManuscript(result.body.manuscript);
          if (view.text === text) clearDraft(view.worldId, bookId, chapterId);
          else writeDraft();
          setStatus(view.text === text ? 'saved' : 'unsaved');
          render();
        } else {
          clearDraft(view.worldId || state.activeWorldId, bookId, chapterId);
        }
        return saved;
      }
      if (result.status === 409 && stillOpen) {
        view.conflict = result.body.conflict || null;
        setStatus('conflict');
        render();
        announceInteraction('failed', 'Chapter changed elsewhere',
          'The saved copy differs from the one you opened. Choose which to keep.');
        return null;
      }
      if (stillOpen) {
        setStatus('error', result.body?.error || 'The chapter could not be saved');
        writeDraft();
        render();
        if (reason !== 'idle') {
          announceInteraction('failed', 'Chapter not saved',
            view.statusDetail, 'Your text is kept in this browser until it saves.');
        }
      }
      return null;
    }

    async function flush(options = {}) {
      if (autosaveTimer) { cancel(autosaveTimer); autosaveTimer = null; }
      if (!isDirty() || view.conflict) return null;
      return save({ reason: 'flush', keepalive: Boolean(options.keepalive) });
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
      applyManuscript(result.body.manuscript);
      return result.body;
    }

    function structureChanged() {
      forgetLinkTargets();
      loadLinkTargets();
      view.checks = null;
    }

    async function newBook() {
      if (!view.worldId) return null;
      const title = await requestTextInput({
        title: 'New book', description: 'A folder with this name is created in the codex vault.',
        confirmLabel: 'Create book',
      });
      if (!title) return null;
      await flush();
      const result = await runCommand({ action: 'create_book', title });
      if (!result) return null;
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
        title: 'Rename book', initial: book.title, confirmLabel: 'Rename',
        description: 'The vault folder is renamed with the book.',
      });
      if (!title || title === book.title) return null;
      await flush();
      const openChapterId = view.chapter?.chapter || null;
      const result = await runCommand({ action: 'rename_book', book: book.id, title });
      if (!result) return null;
      view.bookId = result.book.id;
      structureChanged();
      if (view.chapter) {
        view.chapter.book = result.book.id;
        rememberSelection();
      }
      render();
      if (openChapterId && !view.chapter) await openChapter(result.book.id, openChapterId);
      return result.book;
    }

    async function deleteBook() {
      const book = currentBook();
      if (!book) return null;
      const confirmed = await requestConfirmation({
        eyebrow: 'Move to trash',
        title: `Move “${book.title}” to the manuscript trash?`,
        description: `${book.chapters.length} chapter${book.chapters.length === 1 ? '' : 's'} and their history move to codex/novels/.trash inside the world folder. Nothing is deleted.`,
        confirmLabel: 'Move to trash',
      });
      if (!confirmed) return null;
      await flush();
      const result = await runCommand({ action: 'delete_book', book: book.id });
      if (!result) return null;
      structureChanged();
      closeChapter();
      view.bookId = view.manuscript.books[0]?.id || null;
      rememberSelection();
      render();
      const next = currentBook();
      if (next?.chapters?.[0]) await openChapter(next.id, next.chapters[0].file);
      return result;
    }

    async function newChapter() {
      const book = currentBook();
      if (!book) return null;
      const title = await requestTextInput({
        title: 'New chapter', description: 'A Markdown file with this name is created in the book folder.',
        confirmLabel: 'Create chapter',
      });
      if (!title) return null;
      await flush();
      const result = await runCommand({
        action: 'create_chapter', book: book.id, title,
        after: view.chapter?.chapter || null,
      });
      if (!result) return null;
      structureChanged();
      const created = result.book.chapters.find(row => row.title === title)
        || result.book.chapters.find(row => row.file.toLowerCase() === title.trim().toLowerCase());
      render();
      if (created) await openChapter(result.book.id, created.file);
      return created || null;
    }

    async function renameChapter() {
      if (!view.chapter) return null;
      const title = await requestTextInput({
        title: 'Rename chapter', initial: view.chapter.title, confirmLabel: 'Rename',
        description: 'The chapter file and its history are renamed together.',
      });
      if (!title || title === view.chapter.title) return null;
      await flush();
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
        eyebrow: 'Move to trash',
        title: `Move “${view.chapter.title}” to the manuscript trash?`,
        description: 'The chapter and its history move to codex/novels/.trash inside the world folder. Nothing is deleted.',
        confirmLabel: 'Move to trash',
      });
      if (!confirmed) return null;
      await flush();
      const chapterId = view.chapter.chapter;
      const result = await runCommand({
        action: 'delete_chapter', book: view.bookId, chapter: chapterId,
      });
      if (!result) return null;
      structureChanged();
      clearDraft(view.worldId, view.bookId, chapterId);
      closeChapter();
      render();
      const next = currentBook()?.chapters?.[0];
      if (next) await openChapter(view.bookId, next.file);
      return result;
    }

    async function moveChapter(direction) {
      const book = currentBook();
      if (!book || !view.chapter) return null;
      const order = book.chapters.map(row => row.file);
      const index = order.indexOf(view.chapter.chapter);
      const target = index + direction;
      if (index < 0 || target < 0 || target >= order.length) return null;
      [order[index], order[target]] = [order[target], order[index]];
      const result = await runCommand({ action: 'reorder', book: book.id, order });
      render();
      return result;
    }

    async function setChapterStatus(status) {
      if (!view.chapter) return null;
      const result = await runCommand({
        action: 'set_status', book: view.bookId, chapter: view.chapter.chapter, status,
      });
      if (result) view.chapter.status = status;
      render();
      return result;
    }

    async function setChapterTarget(value) {
      if (!view.chapter) return null;
      const target = Math.max(0, Math.floor(Number(value) || 0));
      const result = await runCommand({
        action: 'set_target', book: view.bookId, chapter: view.chapter.chapter,
        target_words: target,
      });
      if (result) view.chapter.target_words = target;
      render();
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
        announceInteraction('failed', 'History copy not available',
          result.body?.error || 'The copy could not be read.');
        return null;
      }
      const confirmed = await requestConfirmation({
        eyebrow: 'Restore history',
        title: 'Replace the editor text with this earlier copy?',
        description: `The earlier copy has ${formatWords(result.body.words)}; the editor holds ${formatWords(wordCount(view.text))}. The current text is kept in history when the restore saves.`,
        confirmLabel: 'Restore copy',
      });
      if (!confirmed) return null;
      view.text = result.body.markdown || '';
      setStatus('unsaved');
      render();
      writeDraft();
      return save({ reason: 'restore' });
    }

    function exportBook(format) {
      const book = currentBook();
      if (!book || !format) return null;
      flush();
      const url = manuscriptUrl(view.worldId, '/export', { book: book.id, format });
      openExternal(url, '_blank');
      return url;
    }

    // ------------------------------------------------------------------
    // Rendering
    // ------------------------------------------------------------------

    function renderStatus() {
      const status = el(ids.status);
      if (!status) return;
      const copy = {
        idle: '',
        saved: 'Saved',
        unsaved: 'Unsaved changes',
        saving: 'Saving…',
        conflict: 'Saved copy differs',
        error: view.statusDetail ? `Not saved · ${view.statusDetail}` : 'Not saved',
      };
      status.textContent = copy[view.status] ?? '';
      status.dataset.state = view.status;
      const save_ = el(ids.save);
      if (save_) save_.disabled = !isDirty() || view.saving || Boolean(view.conflict);
    }

    function renderWords() {
      const words = el(ids.words);
      if (!words || !view.chapter) return;
      const count = wordCount(view.text);
      const target = Number(view.chapter.target_words || 0);
      words.textContent = target
        ? `${formatWords(count)} of ${target.toLocaleString()}`
        : formatWords(count);
    }

    function renderBooks() {
      const select = el(ids.bookSelect);
      const books = view.manuscript?.books || [];
      if (select) {
        select.innerHTML = books.map(row =>
          `<option value="${escapeHtml(row.id)}"${row.id === view.bookId ? ' selected' : ''}>${escapeHtml(row.title)}</option>`).join('');
        select.disabled = books.length === 0;
      }
      const book = currentBook();
      const bookWords = el(ids.bookWords);
      if (bookWords) {
        bookWords.textContent = book
          ? (book.target_words
            ? `${formatWords(book.words)} of ${Number(book.target_words).toLocaleString()}`
            : formatWords(book.words))
          : '';
      }
      for (const id of [ids.renameBook, ids.deleteBook, ids.newChapter, ids.export]) {
        const control = el(id);
        if (control) control.disabled = !book;
      }
      const newBook_ = el(ids.newBook);
      if (newBook_) newBook_.disabled = !view.worldId;
    }

    function renderChapters() {
      const list = el(ids.chapterList);
      if (!list) return;
      const book = currentBook();
      const rows = book?.chapters || [];
      if (!book) {
        list.innerHTML = '';
        return;
      }
      if (!rows.length) {
        list.innerHTML = '<li class="manuscript-chapter-empty">No chapters yet. Add the first one.</li>';
        return;
      }
      list.innerHTML = rows.map((row, index) => {
        const active = view.chapter && view.chapter.chapter === row.file;
        const words = (active && !view.saving) ? wordCount(view.text) : row.words;
        return `<li><button type="button" class="manuscript-chapter${active ? ' active' : ''}"
            data-chapter="${escapeHtml(row.file)}" aria-current="${active ? 'true' : 'false'}">
          <span class="manuscript-chapter-index">${index + 1}</span>
          <span class="manuscript-chapter-title">${escapeHtml(row.title)}</span>
          <span class="manuscript-chapter-meta">${escapeHtml(STATUS_LABELS[row.status] || row.status)} · ${formatWords(words)}</span>
        </button></li>`;
      }).join('');
    }

    function renderEditor() {
      const empty = el(ids.empty);
      const workspace = el(ids.workspace);
      const open = Boolean(view.chapter);
      if (empty) {
        empty.classList.toggle('hidden', open);
        const message = empty.querySelector?.('p');
        if (message) {
          message.textContent = !view.worldId
            ? 'Open a world from the library to write in its vault.'
            : !currentBook()
              ? 'Create a book to start writing. Each chapter is a Markdown file in the codex vault.'
              : 'Add a chapter, or choose one from the list.';
        }
      }
      if (workspace) workspace.classList.toggle('hidden', !open);
      applyStyle();
      if (!open) return;
      mountSurface();
      const title = el(ids.title);
      if (title) title.textContent = view.chapter.title;
      pushTextToSurface();
      renderWords();
      const status = el(ids.chapterStatus);
      if (status && status.value !== view.chapter.status) status.value = view.chapter.status;
      const target = el(ids.target);
      if (target && String(target.value) !== String(view.chapter.target_words || '')) {
        target.value = view.chapter.target_words || '';
      }
      const book = currentBook();
      const index = book ? book.chapters.findIndex(row => row.file === view.chapter.chapter) : -1;
      const up = el(ids.moveUp);
      const down = el(ids.moveDown);
      if (up) up.disabled = index <= 0;
      if (down) down.disabled = index < 0 || !book || index >= book.chapters.length - 1;
      const history = el(ids.history);
      if (history) {
        const copies = view.chapter.history || [];
        history.innerHTML = '<option value="">Earlier copies…</option>' + copies.map(row =>
          `<option value="${escapeHtml(row.stamp)}">${escapeHtml(formatStamp(row.stamp))} · ${Number(row.bytes).toLocaleString()} bytes</option>`).join('');
        history.disabled = copies.length === 0;
      }
      const conflict = el(ids.conflict);
      if (conflict) {
        conflict.classList.toggle('hidden', !view.conflict);
        const text = el(ids.conflictText);
        if (text && view.conflict) {
          text.textContent = `The saved chapter now has ${formatWords(view.conflict.words)}; your editor holds ${formatWords(wordCount(view.text))}. Keep yours to overwrite the saved copy (it is kept in history), or take the saved copy and discard yours.`;
        }
      }
      if (surface) surface.setReadOnly(Boolean(view.conflict));
      renderFigures();
      renderReadState();
    }

    function formatStamp(stamp) {
      const match = /^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})/.exec(String(stamp || ''));
      if (!match) return String(stamp || '');
      return `${match[1]}-${match[2]}-${match[3]} ${match[4]}:${match[5]}:${match[6]} UTC`;
    }

    function render() {
      renderBooks();
      renderChapters();
      renderEditor();
      renderStatus();
      renderSide();
      renderLinkMenu();
    }

    // ------------------------------------------------------------------
    // Lifecycle
    // ------------------------------------------------------------------

    /* Every path that changes the chapter text ends here: the textarea's
       input event and the rich editor's transactions alike. */
    function handleTextChange(text) {
      if (!view.chapter) return;
      view.text = String(text ?? '');
      writeDraft();
      setStatus(isDirty() ? 'unsaved' : 'saved');
      renderWords();
      if (isDirty()) scheduleAutosave();
    }

    function onInput(event) {
      if (!view.chapter) return;
      const text = String(event?.target?.value ?? el(ids.editor)?.value ?? '');
      surfaceText = text;
      handleTextChange(text);
    }

    function onKeydown(event) {
      const key = String(event?.key || '').toLowerCase();
      if (key === 's' && (event.metaKey || event.ctrlKey)) {
        event.preventDefault?.();
        flush();
      }
    }

    function init() {
      if (initialized) return controller;
      initialized = true;
      const side = recallSide();
      view.sideOpen = side.open;
      view.sideTab = side.tab;
      listen(el(ids.editor), 'input', onInput);
      listen(el(ids.editor), 'keydown', onKeydown);
      listen(el(ids.editor), 'blur', () => { flush(); });
      listen(el(ids.save), 'click', () => { flush(); });
      listen(el(ids.bookSelect), 'change', async event => {
        const bookId = event?.target?.value;
        if (!bookId || bookId === view.bookId) return;
        await flush();
        closeChapter();
        view.bookId = bookId;
        view.checks = null;
        rememberSelection();
        render();
        const first = currentBook()?.chapters?.[0];
        if (first) openChapter(bookId, first.file);
        if (view.reading) buildReadView();
      });
      listen(el(ids.newBook), 'click', () => { newBook(); });
      listen(el(ids.renameBook), 'click', () => { renameBook(); });
      listen(el(ids.deleteBook), 'click', () => { deleteBook(); });
      listen(el(ids.newChapter), 'click', () => { newChapter(); });
      listen(el(ids.renameChapter), 'click', () => { renameChapter(); });
      listen(el(ids.deleteChapter), 'click', () => { deleteChapter(); });
      listen(el(ids.moveUp), 'click', () => { moveChapter(-1); });
      listen(el(ids.moveDown), 'click', () => { moveChapter(1); });
      listen(el(ids.chapterList), 'click', event => {
        const button = event?.target?.closest?.('[data-chapter]');
        if (!button || !view.bookId) return;
        openChapter(view.bookId, button.dataset.chapter);
      });
      listen(el(ids.chapterStatus), 'change', event => {
        setChapterStatus(event?.target?.value);
      });
      listen(el(ids.target), 'change', event => {
        setChapterTarget(event?.target?.value);
      });
      listen(el(ids.history), 'change', event => {
        const stamp = event?.target?.value;
        if (event?.target) event.target.value = '';
        if (stamp) restoreHistory(stamp);
      });
      listen(el(ids.keepMine), 'click', () => { keepMine(); });
      listen(el(ids.takeTheirs), 'click', () => { takeTheirs(); });
      listen(el(ids.format), 'click', event => {
        const button = event?.target?.closest?.('[data-format]');
        if (!button || !surface || surface.kind !== 'prosemirror') return;
        event.preventDefault?.();
        surface.command(button.dataset.format);
      });
      listen(el(ids.format), 'mousedown', event => {
        // Keep the selection in the editor while a toolbar button is pressed.
        if (event?.target?.closest?.('[data-format]')) event.preventDefault?.();
      });
      listen(el(ids.figure), 'change', event => {
        const path = event?.target?.value;
        if (event?.target) event.target.value = '';
        if (path) insertFigure(path);
      });
      listen(el(ids.export), 'change', event => {
        const format = event?.target?.value;
        if (event?.target) event.target.value = '';
        if (format) exportBook(format);
      });
      listen(el(ids.readToggle), 'click', () => { setReading(!view.reading); });
      listen(el(ids.readClose), 'click', () => { setReading(false); });
      listen(el(ids.readPrint), 'click', () => { printBook(); });
      listen(el(ids.linkMenu), 'mousedown', event => {
        const button = event?.target?.closest?.('[data-index]');
        if (!button) return;
        event.preventDefault?.();
        acceptLinkItem(linkMenu.items[Number(button.dataset.index)]);
      });
      listen(el(ids.sideToggle), 'click', () => { setSideOpen(!view.sideOpen); });
      listen(el(ids.sideTabs), 'click', event => {
        const button = event?.target?.closest?.('[data-side-tab]');
        if (button) setSideTab(button.dataset.sideTab);
      });
      listen(el(ids.sideStyle), 'change', event => {
        const control = event?.target;
        const key = control?.dataset?.styleKey;
        if (!key) return;
        const value = control.type === 'checkbox' ? Boolean(control.checked)
          : control.type === 'range' || control.type === 'number' ? Number(control.value) : control.value;
        setBookStyle({ [key]: value });
      });
      listen(el(ids.sideStyle), 'input', event => {
        const control = event?.target;
        if (control?.dataset?.styleKey !== 'font_size') return;
        const sizeValue = el(ids.styleSizeValue);
        if (sizeValue) sizeValue.textContent = `${control.value}px`;
      });
      listen(el(ids.checksRun), 'click', () => { runChecks(); });
      listen(el(ids.checksBody), 'click', event => {
        const button = event?.target?.closest?.('[data-open-chapter]');
        if (!button || !view.bookId) return;
        openChapter(view.bookId, button.dataset.openChapter);
      });
      listen(el(ids.sideSearch), 'input', event => {
        view.sideQuery = String(event?.target?.value ?? '');
        renderSide();
      });
      listen(el(ids.sideResults), 'click', event => {
        const button = event?.target?.closest?.('[data-title]');
        if (!button) return;
        openLinkTarget(button.dataset.path || button.dataset.title);
      });
      listen(el(ids.sideBody), 'click', event => {
        const link = event?.target?.closest?.('[data-wikilink]');
        if (!link) return;
        event.preventDefault?.();
        openLinkTarget(link.getAttribute('data-wikilink'));
      });
      listen(el(ids.sideOpen), 'click', () => {
        const page = view.sidePage;
        if (!page || page.missing) return;
        if (typeof openCodexArticle === 'function') openCodexArticle(page.title);
        switchTab('dossier');
      });
      listen(document, 'visibilitychange', () => {
        if (document.visibilityState === 'hidden') flush({ keepalive: true });
      });
      listen(context.window, 'beforeunload', () => { flush({ keepalive: true }); });
      return controller;
    }

    function dispose() {
      if (autosaveTimer) { cancel(autosaveTimer); autosaveTimer = null; }
      while (ownedListeners.length) {
        const listener = ownedListeners.pop();
        listener.target.removeEventListener?.(
          listener.type, listener.handler, listener.options);
      }
      if (surface) { surface.destroy(); surface = null; surfaceText = ''; }
      initialized = false;
    }

    const controller = Object.freeze({
      init,
      dispose,
      load,
      render,
      flush,
      save,
      openChapter,
      newBook,
      newChapter,
      keepMine,
      takeTheirs,
      onInput,
      openLinkTarget,
      setSideOpen,
      setSideTab,
      setBookStyle,
      setReading,
      buildReadView,
      runChecks,
      exportBook,
      insertFigure,
      loadLinkTargets,
      loadFigures,
      surface: () => surface,
      view,
      linkMenu,
      isDirty,
      ids,
    });
    return controller;
  }

  return Object.freeze({
    create,
    wordCount,
    draftKey,
    linkQueryBefore,
    filterLinkTargets,
    resolveLinkTarget,
    encodePath,
    isFigurePath,
    figureSrc,
    figureEmbeds,
    styleToCss,
    paginate,
    chapterHeading,
    AUTOSAVE_DELAY_MS,
    DRAFT_PREFIX,
    SELECTION_PREFIX,
    SIDE_KEY,
    STATUS_LABELS,
    STYLE_DEFAULTS,
    PAGE_SIZES,
  });
}));
