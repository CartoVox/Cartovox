/* Manuscript text helpers: the pure, DOM-free part of the editor.

   Word counting, chapter outlines, `[[link]]` parsing and ranking, figure
   paths, and the typesetting maths (book style → CSS, print page rules).
   The server counts words the same way; keep WORD_RE and count_words in
   world/manuscript/metrics.py in step. */
(function attachAtlasManuscriptText(root, factory) {
  const isNode = typeof module === 'object' && module.exports;
  const design = isNode ? require('./manuscript-design.js') : root.AtlasManuscriptDesign;
  // prose-analysis.js loads with the Write workspace, after this module (the
  // scene handoff needs this one on the World map), so it is looked up when used.
  const prose = () => (isNode ? require('./prose-analysis.js') : root.AtlasProseAnalysis);
  const api = factory(design, prose);
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasManuscriptText = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function manuscriptTextModule(Design, Prose) {
  'use strict';
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps the device's own, as toLocaleString() wrote it.
  const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const DRAFT_PREFIX = 'cartovox.manuscriptDraft.v1:';
  const SELECTION_PREFIX = 'cartovox.manuscriptSelection.v1:';
  // The chapter open beside the one being written, per world (manuscript-store.js writes it).
  const BESIDE_PREFIX = 'cartovox.manuscriptBeside.v1:';
  const ZOOM_LEVELS = Object.freeze([75, 85, 100, 110, 125, 150, 175, 200]);
  const AUTOSAVE_DELAY_MS = 1500;
  const LINK_MENU_LIMIT = 8;
  const SIDE_TABS = Object.freeze(['plan', 'draft', 'world', 'search', 'style', 'insights', 'trash']);
  // One vocabulary for the scene panel and reviewed scene-start dialog.
  // Values are the saved journey keys; labels remain author-facing.
  const SCENE_TRAVEL_OPTIONS = [
    ['foot', 'On foot'], ['horse', 'Horseback'], ['caravan', 'Caravan'],
    ['wagon', 'Ox wagon'], ['courier', 'Relay courier'], ['march', 'Marching column'],
    ['ship', 'Sailing ship'], ['rail', 'By rail'], ['riverboat', 'River boat'],
    ['griffon', 'Griffon'], ['dragon', 'Dragon'], ['airship', 'Airship'],
  ].map(([value, label]) => `<option value="${value}" data-i18n="${label}">${label}</option>`).join('');
  // U+FFFC stands in for a leaf node (an existing link) when reading the
  // text before the cursor, so a query never crosses one.
  const LEAF = '￼';
  const LINK_QUERY_RE = /\[\[([^\[\]￼\n]*)$/;
  const LINK_CLOSE_RE = /\[\[([^\[\]￼\n]+)\]$/;
  const EMBED_RE = /!\[\[([^\]|\n]+)(?:\|([^\]\n]*))?\]\]/g;
  // The same shapes the server accepts as a figure: a whole-world sheet, a
  // plate, or a city plan. Anything else stays a link, never an image.
  // Plates and city plans are kept as WebP; older chapters name them .png.
  const FIGURE_RE = /^(?:(?:[0-9]{2}_[a-z0-9_]+|renders\/manuscript\/figures\/[A-Za-z0-9_.-]+|arms\/[A-Za-z0-9_-]+)\.png|(?:plates|city_plans)\/[A-Za-z0-9_.-]+\.(?:png|webp))$/;
  const STATUS_LABELS = Object.freeze({
    outline: 'Outline', draft: 'Draft', revising: 'Revising', done: 'Done',
  });
  /* Which vault pages come first for an empty or short query: the places a
     novelist links most, then the long tail of natural regions. */
  const KIND_PRIORITY = Object.freeze({
    // A region world's own towns and divisions (no vault page; from its gazetteer).
    regionplaces: -2, regiondivisions: -1,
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
    // Bundled reading faces (web/vendor/fonts) for dyslexic and low-vision writers.
    atkinson: '"Atkinson Hyperlegible", Verdana, "Helvetica Neue", Arial, sans-serif',
    opendyslexic: 'OpenDyslexic, "Comic Sans MS", Verdana, sans-serif',
  });
  /* Faces the writing view may use on this computer alone, whatever the
     book's own font: '' means the book's font. */
  const SCREEN_FONTS = Object.freeze(['', 'atkinson', 'opendyslexic']);
  const HEADING_STACKS = Object.freeze({
    display: 'var(--display)',
    serif: null,
    sans: '"Inter Variable", Inter, "Helvetica Neue", Arial, sans-serif',
  });
  const MEASURES = Object.freeze({ narrow: '560px', normal: '680px', wide: '820px', full: 'none' });
  const STYLE_DEFAULTS = Object.freeze({
    author: '', subtitle: '', font: 'georgia', heading_font: 'display', font_size: 17,
    line_height: '1.65', measure: 'normal', paragraphs: 'spaced', page_margin: 'normal', header: 'author-title',
    footer: 'page', page_size: 'a4', page_gutter: 'none', keep_lines: '2', chapter_numbers: true, opening: 'plain', scene_break: 'stars',
    print_bleed: 'none', crop_marks: false,
    copyright: '', dedication: '', acknowledgements: '', about_author: '', also_by: '', contents_page: false,
    copyright_notice: false, publication_date: '', language: 'auto', dramatis_personae: false, glossary: false,
    campaign: '',
    ...Design.defaults,
  });
  /* Front and back matter pages, in print order (world/manuscript/base.py
     MATTER_PAGES): the field, its page's heading, and where it goes. */
  const MATTER_PAGES = Object.freeze([
    ['copyright', '', 'front'], ['dedication', '', 'front'],
    ['acknowledgements', 'Acknowledgements', 'back'], ['about_author', 'About the author', 'back'],
    ['also_by', 'Also by the author', 'back'],
  ]);
  // The Also by page's heading when the book names its author (base.py ALSO_BY_HEADING).
  const ALSO_BY_HEADING = 'Also by {author}';
  /* What a scene break prints as (world/manuscript/base.py SCENE_BREAK_MARKS);
     "space" is a blank line. */
  const SCENE_BREAK_MARKS = Object.freeze({
    stars: '* * *', asterism: '\u2042', fleuron: '\u2766', dots: '\u00b7 \u00b7 \u00b7', space: '',
  });
  /* Pages at CSS pixels (96 to the inch): the same sizes the docx export
     names (world/manuscript/base.py PAGE_SIZES_TWIPS). */
  const PAGE_SIZES = Object.freeze({
    letter: { width: 816, height: 1056, label: 'US Letter' },
    a4: { width: 794, height: 1123, label: 'A4' },
    trade: { width: 576, height: 864, label: '6 × 9 in' },
    '5x8': { width: 480, height: 768, label: '5 × 8 in' },
    '5.25x8': { width: 504, height: 768, label: '5.25 × 8 in' },
    '5.5x8.5': { width: 528, height: 816, label: '5.5 × 8.5 in' },
    '6.14x9.21': { width: 589, height: 884, label: 'Royal 6.14 × 9.21 in' },
    a5: { width: 559, height: 794, label: 'A5' },
    'b-format': { width: 486, height: 750, label: 'B-format 5.06 × 7.81 in' },
  });
  const PAGE_MARGINS = Object.freeze({ narrow: 48, normal: 72, wide: 96 });
  /* Extra room on the bound edge of a printed page (PAGE_GUTTERS_TWIPS). */
  const PAGE_GUTTERS = Object.freeze({ none: 0, narrow: 12, normal: 24, wide: 36 });
  /* Print / PDF for a printer: a bleed beyond the trim on every side (3 mm,
     or the ⅛ inch US printers ask for), and crop marks in a slug outside
     it. The trim's own page and margins are unchanged: the sheet grows and
     its margins with it, so the text block stays where it was. The safe
     line Read draws is where a printer's cut may wander to. */
  const PRINT_BLEEDS = Object.freeze({ none: 0, '3mm': 3 * 96 / 25.4, '0.125in': 12 });
  const SAFE_INSETS = Object.freeze({ none: 0, '3mm': 5 * 96 / 25.4, '0.125in': 24 });
  const CROP_SLUG = 27;
  // Crop marks stop this far short of the bleed, so a cut never shows one.
  const CROP_GAP = 3;

  /* Counting a chapter's words and splitting it into scenes each walk the
     whole text, and within one frame the status bar, the binder, the scene
     list and the outline all ask the same question about the same string.
     Remember the last answer to each: a keystroke makes a new string, so a
     changed chapter never reads a stale one. The rows handed back are
     shared and every caller only reads them. */
  const NO_SCENES = Object.freeze([]);
  let countMemo = { text: null, count: 0 };
  let scenesMemo = { text: null, metadata: null, rows: null };

  /* One counter for the status bar, the Insights panel and the server:
     prose-analysis.js owns the rules (world/manuscript/metrics.py mirrors). */
  function wordCount(text) {
    if (typeof text === 'string' && text === countMemo.text) return countMemo.count;
    const count = Prose().wordCount(text);
    if (typeof text === 'string') countMemo = { text, count };
    return count;
  }

  /* Words in a passage, by the same rules, without touching the memo that
     holds the open chapter's count: counting a selection must not make the
     next count of a long chapter start again. */
  function passageWordCount(text) {
    return Prose().wordCount(String(text || ''));
  }

  function chapterOutline(markdown) {
    const rows = [];
    String(markdown || '').split(/\r?\n/).forEach((line, lineIndex) => {
      const match = /^(#{2,3})\s+(.+?)\s*#*\s*$/.exec(line);
      if (!match) return;
      rows.push({ level: match[1].length, title: match[2], line: lineIndex + 1 });
    });
    return rows;
  }

  function replaceAllLiteral(text, find, replacement) {
    const source = String(text || '');
    const needle = String(find || '');
    if (!needle) return { text: source, count: 0 };
    const pieces = source.split(needle);
    return { text: pieces.join(String(replacement || '')), count: pieces.length - 1 };
  }

  function chapterLinks(markdown) {
    const rows = [];
    const seen = new Set();
    const pattern = /(^|[^!])\[\[([^\]|\n]+)(?:\|[^\]\n]*)?\]\]/g;
    let match;
    while ((match = pattern.exec(String(markdown || '')))) {
      const target = match[2].split('#')[0].trim();
      const key = target.toLowerCase();
      if (target && !seen.has(key)) { rows.push(target); seen.add(key); }
    }
    return rows;
  }

  const SCENE_MARKER_RE = /^[ \t]*<!-- atlas:scene id=([A-Za-z0-9_-]{1,40}) -->[ \t]*$/gm;
  const OPENING_SCENE = 'open';

  /* The chapter as ordered scenes: the text before the first marker is the
     implicit opening scene; each marker starts the next. Mirrors
     world/manuscript/scenes.py. */
  function chapterScenes(markdown, metadata = NO_SCENES) {
    if (markdown === scenesMemo.text && metadata === scenesMemo.metadata) return scenesMemo.rows;
    const rows = splitChapterScenes(markdown, metadata);
    scenesMemo = { text: markdown, metadata, rows };
    return rows;
  }

  function splitChapterScenes(markdown, metadata) {
    const text = String(markdown || '');
    const byId = new Map((metadata || []).map(row => [row.id, row]));
    const markers = [];
    SCENE_MARKER_RE.lastIndex = 0;
    let match;
    while ((match = SCENE_MARKER_RE.exec(text))) markers.push({ id: match[1], start: match.index, end: match.index + match[0].length });
    const segments = [];
    if (!markers.length) {
      if (text.trim()) segments.push({ id: OPENING_SCENE, start: 0, end: text.length });
    } else {
      if (text.slice(0, markers[0].start).trim()) segments.push({ id: OPENING_SCENE, start: 0, end: markers[0].start });
      markers.forEach((marker, index) => {
        segments.push({ id: marker.id, start: marker.start, end: index + 1 < markers.length ? markers[index + 1].start : text.length });
      });
    }
    return segments.map((segment, index) => {
      const meta = byId.get(segment.id) || {};
      return {
        id: segment.id, index, start: segment.start, end: segment.end,
        words: wordCount(text.slice(segment.start, segment.end)),
        title: meta.title || '', pov: meta.pov || '', location: meta.location || '', when: meta.when || '', summary: meta.summary || '',
        plotlines: Array.isArray(meta.plotlines) ? meta.plotlines : [],
        characters: Array.isArray(meta.characters) ? meta.characters : [],
        location_id: meta.location_id || '',
        day: meta.day ?? null, hour: meta.hour ?? null, year: meta.year ?? null,
        travel_mode: meta.travel_mode || '', chronology: meta.chronology || '', journey_from_id: meta.journey_from_id || '', journey_exception: meta.journey_exception || '',
        travel_profile: meta.travel_profile || 'balanced', travel_party_size: meta.travel_party_size ?? 4,
        travel_season: meta.travel_season || '',
        history_branch: meta.history_branch || 'canon',
        // The way drawn in Travel for this scene's journey.
        ...(meta.journey_drawn ? { journey_drawn: meta.journey_drawn } : {}),
        // The author's colour label and custom fields (manuscript-planning.js).
        colour: meta.colour || '', fields: meta.fields && typeof meta.fields === 'object' ? meta.fields : {},
        ...(meta.chronicle_event_id ? {chronicle_event_id: meta.chronicle_event_id,
          chronicle_event_branch: meta.chronicle_event_branch || meta.history_branch || 'canon'} : {}),
      };
    });
  }

  function nextSceneId(markdown, metadata = []) {
    let highest = 0;
    const ids = chapterScenes(markdown).map(row => row.id).concat((metadata || []).map(row => row.id));
    for (const id of ids) {
      const match = /^s(\d+)$/.exec(String(id || ''));
      if (match) highest = Math.max(highest, Number(match[1]));
    }
    return `s${highest + 1}`;
  }

  function sceneMarker(id) {
    return `<!-- atlas:scene id=${id} -->`;
  }

  /* Fresh scene ids that collide with none of `taken` — the ids already in
     a chapter's text and its saved scene metadata. Each id handed out joins
     the set, so one allocator serves a whole pasted passage. */
  function sceneIdAllocator(taken) {
    const used = new Set(taken || []);
    let highest = 0;
    for (const id of used) {
      const match = /^s(\d+)$/.exec(String(id || ''));
      if (match) highest = Math.max(highest, Number(match[1]));
    }
    return () => {
      const id = `s${++highest}`;
      used.add(id);
      return id;
    };
  }

  /* A chapter holding the same scene id twice — a passage pasted in from
     another chapter, or the same passage twice — keeps the first marker and
     gives every later repeat a fresh id, so the scene list and the manifest
     still name one scene per id. The text comes back untouched when nothing
     repeats. `metadataIds` are the chapter's saved scenes, which a fresh id
     must not shadow either. */
  function renumberDuplicateScenes(markdown, metadataIds = []) {
    const text = String(markdown || '');
    const ids = [];
    SCENE_MARKER_RE.lastIndex = 0;
    let match;
    while ((match = SCENE_MARKER_RE.exec(text))) ids.push(match[1]);
    const fresh = sceneIdAllocator(ids.concat(metadataIds || []));
    const seen = new Set();
    let changed = false;
    const fixed = text.replace(SCENE_MARKER_RE, (marker, id) => {
      if (!seen.has(id)) { seen.add(id); return marker; }
      changed = true;
      return marker.replace(`id=${id}`, `id=${fresh()}`);
    });
    return changed ? fixed : text;
  }

  /* What the status line says for a chapter's save state. */
  /* The save line in the vocabulary every workspace shares: what is kept
     and where ("Saved with this book"), what is still pending ("Changes not
     saved yet") and the recovery copy kept on this device meanwhile. */
  function saveStatusLabel(status, detail = '', options = {}) {
    const copy = {
      idle: '',
      saved: options.book ? t('Saved in {book}', {book: options.book}) : t('Saved with this book'),
      unsaved: options.draftKept ? t('Changes not saved yet · recovery draft kept') : t('Changes not saved yet'),
      saving: t('Saving'),
      conflict: t('Saved copy differs'),
      error: options.retry ? t('Save failed') : detail ? t('Not saved · {detail}', { detail }) : t('Not saved'),
    };
    return copy[status] ?? '';
  }

  /* "Scene 2 · The landing"; the unmarked opening text is Scene 1. */
  function sceneLabel(scene, index = scene?.index) {
    if (!scene) return '';
    const number = t('Scene {number}', { number: Number(index) + 1 });
    return scene.title ? `${number} · ${scene.title}` : number;
  }

  function draftKey(worldId, book, chapter) {
    return `${DRAFT_PREFIX}${worldId}/${book}/${chapter}`;
  }

  function formatWords(count) {
    const words = deviceNumber(Number(count || 0));
    return count === 1 ? t('{count} word', { count: words }) : t('{count} words', { count: words });
  }

  function formatStamp(stamp) {
    const match = /^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})/.exec(String(stamp || ''));
    if (!match) return String(stamp || '');
    return `${match[1]}-${match[2]}-${match[3]} ${match[4]}:${match[5]}:${match[6]} UTC`;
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

  /* The name a reader should see for a vault page. Natural-region pages
     carry their id in the file name ("Aearil (phys_0208)") so two regions
     of one name stay two pages; the id is for the vault, not for prose. */
  function linkTargetName(title) {
    return String(title || '').replace(/ \((?:phys)_\d+\)$/, '');
  }

  /* Vault pages matching a query: prefix matches first, then anywhere in the
     title, then by the kind an author reaches for most. */
  function filterLinkTargets(targets, query, limit = LINK_MENU_LIMIT) {
    // Apostrophes are left out on both sides: a page filed as "Aeledors
    // Watch" is found by typing "Aeledor's", "Aeledor’s" or "Aeledors".
    const fold = value => String(value).toLowerCase().replace(/['’‘`]/g, '');
    const needle = fold(String(query || '').trim());
    const rows = [];
    for (const row of targets || []) {
      const titles = [row.display_title, row.title].filter(Boolean).map(fold);
      if (!titles.length) continue;
      const scores = titles.map(title => {
        if (!needle) return 3;
        if (title === needle) return 0;
        if (title.startsWith(needle)) return 1;
        if (title.split(/[^\p{L}\p{N}]+/u).some(word => word.startsWith(needle))) return 2;
        return title.includes(needle) ? 3 : 4;
      });
      const score = Math.min(...scores);
      if (score < 4) rows.push({ row, score });
    }
    // Within a kind, a ranked target (a region's towns before its hamlets)
    // comes first.
    rows.sort((a, b) => a.score - b.score
      || kindRank(a.row.kind) - kindRank(b.row.kind)
      || (Number(a.row.rank) || 0) - (Number(b.row.rank) || 0)
      || (a.row.display_title || a.row.title).localeCompare(b.row.display_title || b.row.title));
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
    return (targets || []).find(row => String(row.title || '').toLowerCase() === stem)
      || (targets || []).find(row => String(row.display_title || '').toLowerCase() === lower)
      || null;
  }

  function encodePath(path) {
    return String(path || '').split('/').map(encodeURIComponent).join('/');
  }

  function isFigurePath(path) {
    return FIGURE_RE.test(String(path || '').trim());
  }

  /* A realm's arms (world/heraldry.py) are drawn as SVG in the world
     panel's dossiers; as a chapter figure they go in as their PNG. */
  const ARMS_RE = /^arms\/[A-Za-z0-9_-]+\.svg$/;
  function figureSrc(worldId, path) {
    if (!worldId || !(isFigurePath(path) || ARMS_RE.test(String(path || '').trim()))) return null;
    return `/api/worlds/${encodeURIComponent(worldId)}/file/${encodePath(String(path).trim())}`;
  }

  /* Book style as the CSS the editor and the read view share. */
  /** A chapter order with `file` moved to just before or after `target`.
      Returns null when nothing would change or either file is unknown. */
  function moveInOrder(order, file, target, place = 'before') {
    const from = order.indexOf(file);
    if (from < 0 || !order.includes(target) || file === target) return null;
    const next = order.filter(name => name !== file);
    const at = next.indexOf(target) + (place === 'after' ? 1 : 0);
    next.splice(at, 0, file);
    return next.every((name, index) => name === order[index]) ? null : next;
  }

  /** The writing view's font stack: this computer's reading face when one
      is chosen, else the book's own. */
  function screenFontStack(screenFont, style) {
    if (screenFont && SCREEN_FONTS.includes(screenFont)) return FONT_STACKS[screenFont];
    return styleToCss(style).font;
  }

  function styleToCss(style) {
    const m = { ...STYLE_DEFAULTS, ...(style || {}) };
    const af = globalThis.AtlasAuthorFonts;
    const font = af?.fontStack?.(m.font) || FONT_STACKS[m.font] || FONT_STACKS.georgia;
    const h = HEADING_STACKS[m.heading_font];
    return {
      font, headingFont: af?.fontStack?.(m.heading_font) || (h === null ? font : h || HEADING_STACKS.display),
      size: `${Math.min(26, Math.max(13, Number(m.font_size) || 17))}px`, lineHeight: String(m.line_height || '1.65'),
      measure: MEASURES[m.measure] || MEASURES.normal,
      indent: m.paragraphs === 'indent' || m.paragraphs === 'both',
      gap: m.paragraphs === 'spaced' || m.paragraphs === 'both',
      pageMargin: PAGE_MARGINS[m.page_margin] || PAGE_MARGINS.normal,
    };
  }

  /* Split a chapter's Markdown into text and the figures it embeds, so the
     read view can place images where `![[sheet.png|caption]]` stood. */
  function figureEmbeds(markdown) {
    const figures = [];
    const text = String(markdown || '').replace(EMBED_RE, (match, path, caption) => {
      const clean = String(path || '').trim();
      if (!isFigurePath(clean)) return match;
      figures.push({ path: clean, ...Design.figureOptions(String(caption || '').trim()) });
      return `\n\n%%ATLASFIG${figures.length - 1}%%\n\n`;
    });
    return { text, figures };
  }

  /* The words a book adds around its text -- Contents, "Chapter 3", the
     back pages' headings, the standard copyright notice -- are set in the
     book's language (world/manuscript/book_language.py is the same rule):
     its style's `language`, or with "auto" the interface language. `say`
     is that language's translator (AtlasInterfaceLanguage translator());
     without one the words stay English. */
  const BOOK_LANGUAGES = Object.freeze(['en', 'de', 'fr', 'es', 'pt', 'pl']);
  const english = (key, values = {}) => String(key).replace(/\{(\w+)\}/g,
    (match, name) => (name in values ? String(values[name]) : match));
  // A title that already names itself in any book language takes no number.
  const NAMED_CHAPTER_RE = /^(chapter|prologue|epilogue|kapitel|prolog|epilog|chapitre|épilogue|cap[ií]tulo|pr[oó]logo|ep[ií]logo|rozdzia[lł]|front matter)(?![\p{L}\p{N}_])/iu;
  const MONTH_KEYS = Object.freeze(['{day} January {year}', '{day} February {year}', '{day} March {year}',
    '{day} April {year}', '{day} May {year}', '{day} June {year}', '{day} July {year}', '{day} August {year}',
    '{day} September {year}', '{day} October {year}', '{day} November {year}', '{day} December {year}']);

  function bookLanguage(style, interfaceLanguage) {
    const chosen = String(style?.language || 'auto');
    if (BOOK_LANGUAGES.includes(chosen)) return chosen;
    return BOOK_LANGUAGES.includes(interfaceLanguage) ? interfaceLanguage : 'en';
  }

  /* The book's fixed publication date (YYYY-MM-DD), or null for "the day
     it is printed"; book_language.publication_day is the same rule. */
  function publicationDay(style) {
    const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(style?.publication_date || ''));
    if (!match) return null;
    const date = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
    return Number.isNaN(date.getTime()) ? null : date;
  }

  function roman(number) {
    let out = '';
    let rest = Math.max(0, Math.floor(Number(number) || 0));
    for (const [value, letters] of [[1000, 'M'], [900, 'CM'], [500, 'D'], [400, 'CD'], [100, 'C'], [90, 'XC'],
      [50, 'L'], [40, 'XL'], [10, 'X'], [9, 'IX'], [5, 'V'], [4, 'IV'], [1, 'I']]) {
      while (rest >= value) { out += letters; rest -= value; }
    }
    return out;
  }

  /* For each chapter the Part it opens ({ number, label, title }) or null.
     A chapter row's `part` is the title of a Part beginning there; Parts
     are numbered in book order, "Part II" in the book's language
     (book_language.book_parts is the same rule). */
  function bookParts(chapters, say = english) {
    let number = 0;
    return (chapters || []).map(row => {
      const title = String(row?.part || '').trim();
      if (!title) return null;
      number += 1;
      const label = say('Part {number}', { number: roman(number) });
      return { number, label, title, line: say('{part}: {title}', { part: label, title }) };
    });
  }

  function partLine(part) {
    return part.line || part.label;
  }

  function longDate(date, say = english) {
    return say(MONTH_KEYS[date.getMonth()], { day: date.getDate(), year: date.getFullYear() });
  }

  /* The copyright page: the standard notice when the book asks for it,
     then the author's own lines. */
  function copyrightText(style, say = english, date = publicationDay(style) || new Date()) {
    const own = String(style?.copyright || '').trim();
    if (!style?.copyright_notice) return own;
    const author = String(style.author || '').trim();
    const year = date.getFullYear();
    const first = author ? say('Copyright © {year} {author}', { year, author }) : say('Copyright © {year}', { year });
    const notice = [
      `${first}\n${say('All rights reserved.')}`,
      say('No part of this book may be reproduced in any form without the author’s written permission, except for brief quotations in a review.'),
      say('This is a work of fiction. Names, characters, places and events are the author’s invention; any likeness to real people or events is coincidental.'),
      say('This edition: {date}', { date: longDate(date, say) }),
    ].join('\n\n');
    return own ? `${notice}\n\n${own}` : notice;
  }

  /* The titles an Also by page lists for `book`: the world's other books
     by the same author (or with no author named), each series in reading
     order -- a book after the one it follows -- and the rest as the
     Library lists them. */
  function alsoByTitles(books, book) {
    const author = String(book?.style?.author || '').trim().toLowerCase();
    const others = (books || []).filter(row => row && row.id !== book?.id && (!author
      || [author, ''].includes(String(row.style?.author || '').trim().toLowerCase())));
    const ids = new Set(others.map(row => row.id));
    const followers = new Map();
    for (const row of others) {
      const before = ids.has(row.series_follows) ? row.series_follows : '';
      if (!followers.has(before)) followers.set(before, []);
      followers.get(before).push(row);
    }
    const titles = [];
    const seen = new Set();
    const walk = rows => {
      for (const row of rows || []) {
        if (seen.has(row.id)) continue;
        seen.add(row.id);
        titles.push(String(row.title || '').trim());
        walk(followers.get(row.id));
      }
    };
    walk(followers.get(''));
    // A loop of books that follow one another still lists each once.
    walk(others);
    return titles.filter(Boolean);
  }

  /* One matter page's text as it prints ("" leaves the page out). */
  function matterText(style, key, say = english) {
    return key === 'copyright' ? copyrightText(style, say) : String(style?.[key] || '').trim();
  }

  /* A chapter's number counts only the chapters before it that take one:
     a Prologue, an Epilogue, an imported "Front matter" or a chapter that
     names itself does not (book_language.chapter_numbers, the same rule). */
  function chapterNumber(rows, index) {
    if (!Array.isArray(rows)) return index + 1;
    const counted = rows.slice(0, index + 1)
      .filter(row => !NAMED_CHAPTER_RE.test(String(row?.title || ''))).length;
    return Math.max(counted, 1);
  }

  function chapterHeading(row, index, style, say = english, rows = null) {
    const title = String(row?.title || '');
    if (!style?.chapter_numbers) return title;
    if (NAMED_CHAPTER_RE.test(title)) return title;
    return say('Chapter {number}: {title}', { number: chapterNumber(rows, index), title });
  }

  /* The Read view and every export print the chapter's title above its
     text. Many writers also open the chapter with that title as a heading
     (the H1 button, or a chapter imported with its heading), and the book
     then showed it twice. A first heading that only repeats one of `titles`
     is left out of the printed page; it stays in the chapter itself.
     world/manuscript/export.py `without_title_heading` is the same rule. */
  function headingKey(text) {
    return String(text || '').replace(/[*_`]/g, '').replace(/\s+/g, ' ')
      .replace(/[\s.:;,!?—–-]+$/u, '').trim().toLocaleLowerCase();
  }

  function withoutTitleHeading(markdown, titles) {
    const text = String(markdown || '');
    const keys = new Set((titles || []).map(headingKey).filter(Boolean));
    const match = /^\s*#{1,6}[ \t]+([^\n]*?)[ \t#]*(?:\n|$)/.exec(text);
    if (!match || !keys.has(headingKey(match[1]))) return text;
    return text.slice(match[0].length).replace(/^\s*\n/, '');
  }

  /* A scene's Day and Hour fields read on the world's own calendar
     (world/manuscript/scenes.world_calendar): a world of 402 local days of
     26 hours asks for 1–402 and 0–25, not Earth's 1–365 and 0–23. */
  function applySceneCalendar(dayControl, hourControl, calendar) {
    const lastDay = Number(calendar?.last_day) || 365;
    const lastHour = Number.isFinite(Number(calendar?.last_hour)) ? Number(calendar.last_hour) : 23;
    if (dayControl) {
      dayControl.min = '1';
      dayControl.max = String(lastDay);
      dayControl.placeholder = `1–${lastDay}`;
    }
    if (hourControl) {
      hourControl.min = '0';
      hourControl.max = String(lastHour);
      hourControl.placeholder = `0–${lastHour}`;
    }
    return { lastDay, lastHour };
  }

  function printBleed(style) {
    const bleed = PRINT_BLEEDS[style?.print_bleed] || 0;
    const slug = style?.crop_marks ? CROP_SLUG : 0;
    return { bleed, slug, edge: bleed + slug, safe: SAFE_INSETS[style?.print_bleed] || 0 };
  }

  const px = value => `${Math.round(value * 100) / 100}px`;

  function cropMark(width, height, lines) {
    const path = lines.map(([x1, y1, x2, y2]) => `M${x1.toFixed(2)} ${y1.toFixed(2)}L${x2.toFixed(2)} ${y2.toFixed(2)}`).join('');
    const svg = `<svg xmlns='http://www.w3.org/2000/svg' width='${width.toFixed(2)}' height='${height.toFixed(2)}'><path d='${path}' stroke='black' stroke-width='0.5' fill='none'/></svg>`;
    return `url("data:image/svg+xml,${encodeURIComponent(svg)}")`;
  }

  /* The page's four corner boxes, each its exact size, drawing the crop
     marks: the trim's corner sits `edge` in from both page edges. */
  function cropCorners(left, right, top, bottom, edge) {
    const reach = CROP_SLUG - CROP_GAP;
    return [
      `@top-left-corner { content: ${cropMark(left, top, [[0, edge, reach, edge], [edge, 0, edge, reach]])}; }`,
      `@top-right-corner { content: ${cropMark(right, top, [[right - reach, edge, right, edge], [right - edge, 0, right - edge, reach]])}; }`,
      `@bottom-left-corner { content: ${cropMark(left, bottom, [[0, bottom - edge, reach, bottom - edge], [edge, bottom - reach, edge, bottom]])}; }`,
      `@bottom-right-corner { content: ${cropMark(right, bottom, [[right - reach, bottom - edge, right, bottom - edge], [right - edge, bottom - reach, right - edge, bottom]])}; }`,
    ].join(' ');
  }

  function printStyles(book, style, say = english) {
    style = { ...STYLE_DEFAULTS, ...style };
    const size = PAGE_SIZES[style.page_size] || PAGE_SIZES.a4;
    const margin = PAGE_MARGINS[style.page_margin] || PAGE_MARGINS.normal;
    const { edge } = printBleed(style);
    const outer = margin + edge;
    const corners = (left, right) => (style.crop_marks ? ` ${cropCorners(left, right, outer, outer, edge)}` : '');
    const quote = value => '"' + String(value || '').replace(/["\\\x00-\x1f\x7f]/g,
      ch => '\\' + ch.codePointAt(0).toString(16) + ' ') + '"';
    const content = value => String(value || '').split('{page}').map(quote).join(' counter(page) ');
    const gutter = PAGE_GUTTERS[style.page_gutter] || 0;
    // Past a bleed the running heads keep to the trim: their boxes start
    // where the trim does.
    const inset = position => (edge ? ` padding-${position.startsWith('top') ? 'top' : 'bottom'}: ${px(edge)};` : '');
    const box = (position, text) => `@${position} { content: ${text}; font-family: Georgia, serif; font-size: 9pt; overflow: hidden;${inset(position)} }`;
    // A named page outranks :left and :right, so the gutter is restated on
    // each name: right-hand pages bind on their left edge.
    const bound = name => (gutter ? `@page ${name}:right { margin-left: ${px(outer + gutter)};${corners(outer + gutter, outer)} }
      @page ${name}:left { margin-right: ${px(outer + gutter)};${corners(outer, outer + gutter)} }` : '');
    const page = (name, header, footer, extra = '') => `@page ${name} {
      size: ${px(size.width + 2 * edge)} ${px(size.height + 2 * edge)}; margin: ${px(outer)}; ${extra}
      ${box('top-' + style.header_align, header)} ${box('bottom-' + style.footer_align, footer)}${corners(outer, outer)}
    } ${bound(name)}`;
    const keep = style.keep_lines === 'off' ? 1 : (Number(style.keep_lines) || 2);
    const start = Math.max(1, Number(style.page_start) || 1);
    // Front matter pages (copyright, dedication, contents) are not counted:
    // the first chapter page reads the "start at" number however many of
    // them come first, as the Word export's own front section does.
    const rules = [page('atlas-ms-title', 'none', 'none', `counter-increment: page ${start - 1};`),
      page('atlas-ms-matter', 'none', 'none', 'counter-increment: page 0;'),
      // A Part's title page counts but prints no furniture.
      page('atlas-ms-part', 'none', 'none')];
    book.chapters.forEach((row, index) => {
      const chapter = chapterHeading(row, index, style, say, book.chapters);
      const values = runningText(book, style, chapter);
      rules.push(page(`atlas-ms-${index}`, values.header ? content(values.header) : 'none', values.footer ? content(values.footer) : 'none'));
      // A paperback's left-hand pages carry the author instead.
      if (values.verso) rules.push(`@page atlas-ms-${index}:left { ${box('top-' + style.header_align, content(values.verso))} }`);
    });
    // With no cover, the first front page takes the title page's name (see
    // frontPageNames) and so its numbering; with neither, the first chapter
    // page does.
    if (!style.cover_enabled && !frontPageNames(book, style).length) {
      rules.push(`@page atlas-ms-0:first { counter-increment: page ${start}; }`);
    }
    rules.push(`#manuscript-print-content p, #manuscript-print-content li { widows: ${keep}; orphans: ${keep}; }`);
    return '@media print { ' + rules.join('\n') + ' }';
  }

  /* The print page name of each front page before the chapters (front
     matter, then the contents page). Without a cover the first of them
     stands in for the title page: unnumbered, and setting the count so the
     first chapter page reads the book's "start at" number. */
  function frontPageNames(book, style) {
    style = { ...STYLE_DEFAULTS, ...style };
    const count = MATTER_PAGES.filter(([key, , place]) => place === 'front' && matterText(style, key)).length
      + (style.contents_page && book?.chapters?.length ? 1 : 0);
    return Array.from({ length: count }, (_, index) => (
      index === 0 && !style.cover_enabled ? 'atlas-ms-title' : 'atlas-ms-matter'));
  }

  function runningText(book, style, chapter) {
    const header = { 'author-title': [style.author, book.title].filter(Boolean).join(' · '),
      author: style.author, title: book.title, chapter: [book.title, chapter].join(' · '),
      'paperback-title': book.title, 'paperback-chapter': chapter,
      custom: Design.furniture(style.header_text, { ...book, style }, chapter), none: '' }[style.header] || '';
    // A paperback: the author on left-hand pages, the header above on the right.
    const verso = String(style.header || '').startsWith('paperback-') ? (style.author || book.title) : '';
    const footer = { page: '{page}', 'page-title': book.title + ' · {page}',
      custom: Design.furniture(style.footer_text, { ...book, style }, chapter), none: '' }[style.footer] || '';
    return { header, footer, verso };
  }

  return Object.freeze({
    applySceneCalendar,
    printBleed,
    wordCount,
    passageWordCount,
    chapterOutline,
    chapterScenes,
    nextSceneId,
    sceneMarker,
    sceneIdAllocator,
    renumberDuplicateScenes,
    saveStatusLabel,
    sceneLabel,
    OPENING_SCENE,
    replaceAllLiteral,
    chapterLinks,
    draftKey,
    formatWords,
    formatStamp,
    linkQueryBefore,
    filterLinkTargets,
    linkTargetName,
    resolveLinkTarget,
    encodePath,
    isFigurePath,
    figureSrc,
    figureEmbeds,
    styleToCss,
    screenFontStack,
    SCREEN_FONTS,
    moveInOrder,
    printStyles,
    frontPageNames,
    bookLanguage,
    copyrightText,
    publicationDay,
    roman,
    bookParts,
    partLine,
    matterText,
    alsoByTitles,
    longDate,
    BOOK_LANGUAGES,
    runningText,
    chapterHeading,
    withoutTitleHeading,
    AUTOSAVE_DELAY_MS,
    DRAFT_PREFIX,
    SELECTION_PREFIX,
    BESIDE_PREFIX,
    SIDE_TABS,
    SCENE_TRAVEL_OPTIONS,
    ZOOM_LEVELS,
    LEAF,
    LINK_CLOSE_RE,
    STATUS_LABELS,
    STYLE_DEFAULTS,
    SCENE_BREAK_MARKS,
    MATTER_PAGES,
    ALSO_BY_HEADING,
    PAGE_SIZES,
    PAGE_MARGINS,
    PAGE_GUTTERS,
  });
}));
