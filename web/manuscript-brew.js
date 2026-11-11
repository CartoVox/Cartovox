/* A local rulebook desk built on manuscript slots, drafts and conflict handling.
   Snippets are ordinary Markdown. The source surface never round-trips through
   the rich editor, whose CommonMark schema cannot represent Markdown tables. */
(function (root, factory) {
  const text = typeof module === 'object' && module.exports ? require('./manuscript-text.js') : root.AtlasManuscriptText;
  const api = factory(text);
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasManuscriptBrew = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function (Text) {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const snippets = Object.freeze({
    adventure: `# The Lantern Marsh\n\nA short adventure for your table. Replace these details with places and people from your world.\n\n## The hook\n\nA ferryman returns with an unlit lantern and a warning: something beneath the reeds is calling travelers by name.\n\n## Three discoveries\n\n- The abandoned landing hides a fresh trail.\n- A village elder recognizes the lantern's crest.\n- The creature in the marsh is guarding a promise.\n\n> #### At the table\n> Give each traveler a reason to cross the marsh. Let their choices decide whether the guardian becomes an ally.\n\n## Rewards\n\nA safe crossing, a forgotten map, and a favor owed by the ferryman.\n`,
    creature: `> ### Ember marsh drake\n> *Small dragon, unaligned*\n>\n> **Armor class** 13 · **Hit points** 27 · **Speed** 30 ft., swim 30 ft.\n>\n> | STR | DEX | CON | INT | WIS | CHA |\n> |:---:|:---:|:---:|:---:|:---:|:---:|\n> | 12 (+1) | 14 (+2) | 13 (+1) | 6 (−2) | 12 (+1) | 8 (−1) |\n>\n> **Senses** darkvision 60 ft. · **Languages** understands Draconic\n>\n> **Reed camouflage.** The drake blends into dense marsh grass.\n>\n> #### Actions\n> **Bite.** Melee attack: +4 to hit, reach 5 ft., one target. Hit: 6 (1d8 + 2) piercing damage.\n`,
    spell: `### Lantern of the lost\n*1st-level divination*\n\n**Casting time:** 1 action  \n**Range:** Touch  \n**Components:** V, S, M (an unlit lantern)  \n**Duration:** Concentration, up to 10 minutes\n\nA pale light reveals the footprints of a creature you name. Describe how this magic works in your world and agree its rules with your table.\n`,
    item: `### Ferryman's lantern\n*Wondrous item, uncommon*\n\nThis weathered brass lantern sheds soft green light near a safe river crossing.\n\n**A remembered path.** Once each dawn, its bearer may ask the lantern to reveal a route they have walked before. Define the limits with your table.\n`,
    note: `> #### GM note\n> Add a secret, a read-aloud description, or guidance for running this scene.\n`,
    table: `### Marsh encounters\n\n| d6 | Encounter |\n|:---:|:---|\n| 1 | A ferryman searching for a lost passenger |\n| 2 | Lanterns floating against the current |\n| 3 | A drake sleeping under a broken bridge |\n| 4 | Fresh tracks leading into the reeds |\n| 5 | A traveler carrying an unfamiliar map |\n| 6 | A bell ringing beneath the water |\n`,
    pagebreak: '<!-- atlas:pagebreak -->\n',
  });

  function create(ctx) {
    const { view, panes, hub, deps, el, listen, setHtml } = ctx;
    let showing = false;
    let bookKey = '';
    let previewKey = '';
    let timer = null;
    let entering = false;
    let previewOnly = false;
    const main = panes.main;

    async function setBrewing(flag) {
      if (entering) return false;
      if (!flag) { showing = false; renderBrew(); return true; }
      if (!main.slot.chapter) return false;
      const world = view.worldId, book = view.bookId;
      const current = () => world === view.worldId && book === view.bookId && Boolean(main.slot.chapter);
      entering = true;
      try {
        if (!await hub.flush()) return false;
        if (!current()) return false;
        await hub.activatePane(main);
        await hub.setReading(false);
        if (!current()) return false;
        view.insightsOpen = view.outlineOpen = view.diffOpen = false;
        hub.renderInsightsState?.(); hub.renderOutlineState?.(); hub.renderDiffState?.();
        hub.renderReadState();
        // This changes only typesetting. No prose is inserted or rewritten.
        if (hub.currentStyle().page_layout !== 'rulebook') {
          const result = await hub.setBookStyle({ page_layout: 'rulebook', page_theme: 'parchment' });
          if (!result || !current()) return false;
        }
        showing = true;
        bookKey = `${view.worldId}/${view.bookId}`;
        hub.render();
        main.surface?.focus?.();
        return true;
      } finally { entering = false; }
    }

    function renderBrew() {
      const toggle = el('manuscript-brew-toggle');
      const key = `${view.worldId}/${view.bookId}`;
      const style = hub.currentStyle();
      if (key !== bookKey) {
        bookKey = key;
        showing = style.page_layout === 'rulebook';
        previewKey = '';
      }
      const open = showing && Boolean(main.slot.chapter) && style.page_layout === 'rulebook';
      const pane = el(main.ids.pane);
      pane?.classList?.toggle?.('is-brewing', open);
      el('manuscript-layout')?.classList?.toggle?.('ms-brew-open', open);
      el('manuscript-brew-desk')?.setAttribute?.('data-brew-pane', previewOnly ? 'preview' : 'source');
      el('manuscript-brew-tools')?.classList?.toggle?.('hidden', !open);
      const host = el('manuscript-brew-preview');
      host?.classList?.toggle?.('hidden', !open);
      if (toggle) {
        toggle.disabled = !main.slot.chapter;
        toggle.setAttribute?.('aria-pressed', open ? 'true' : 'false');
      }
      if (!open || !host || typeof deps.document.createElement !== 'function') return;
      const readonly = Boolean(main.slot.conflict || main.slot.draftBusy);
      const snippet = el('manuscript-brew-snippet');
      if (snippet) snippet.disabled = readonly;
      const theme = el('manuscript-brew-theme');
      if (theme) theme.value = style.page_theme;
      const maps = el('manuscript-brew-map');
      if (maps) {
        setHtml(maps, '<option value="" data-i18n="Choose a map">Choose a map</option>' + (view.figures || []).map(row =>
          `<option value="${deps.escapeHtml(row.path)}">${deps.escapeHtml(row.label || row.path)}</option>`).join(''));
        maps.disabled = readonly || !view.figures?.length;
      }
      const next = JSON.stringify([bookKey, main.slot.chapter.chapter, main.slot.chapter.title, main.slot.text, style]);
      if (previewKey === next) return;
      previewKey = next;
      const page = deps.document.createElement('article');
      page.className = 'manuscript-page ms-brew-sheet';
      page.dataset.pageLayout = style.page_layout;
      page.dataset.pageTheme = style.page_theme;
      const css = Text.styleToCss(style);
      page.style.setProperty('--ms-font', css.font);
      page.style.setProperty('--ms-heading-font', css.headingFont);
      page.style.setProperty('--ms-size', css.size);
      page.style.setProperty('--ms-line', css.lineHeight);
      const heading = deps.document.createElement('h2');
      heading.className = 'manuscript-page-chapter';
      heading.textContent = main.slot.chapter.title;
      page.appendChild(heading);
      page.appendChild(hub.renderChapterBody(main.slot.text));
      host.replaceChildren(page);
    }

    function scheduleBrew() {
      if (!showing) return;
      if (timer) deps.cancel(timer);
      timer = deps.schedule(() => { timer = null; renderBrew(); }, 180);
    }

    async function insertSnippet(text) {
      if (!text || !main.slot.chapter || main.slot.conflict || main.slot.draftBusy) return;
      const world = view.worldId, book = view.bookId, chapter = main.slot.chapter.chapter;
      const source = el(main.ids.editor);
      const start = Number(source?.selectionStart || 0), end = Number(source?.selectionEnd || start);
      await hub.activatePane(main);
      if (world !== view.worldId || book !== view.bookId || chapter !== main.slot.chapter?.chapter) return;
      if (main.slot.conflict || main.slot.draftBusy) return;
      // Selecting a snippet must not turn it into a whole-chapter replacement.
      const markdown = main.slot.text;
      const before = markdown.slice(0, start), after = markdown.slice(end);
      const inserted = `${before && !before.endsWith('\n\n') ? '\n\n' : ''}${text}${after && !after.startsWith('\n\n') ? '\n\n' : ''}`;
      if (source) { source.selectionStart = start; source.selectionEnd = end; }
      main.surface?.insertText?.(inserted);
      main.surface?.focus?.();
      renderBrew();
    }

    function bindBrew() {
      listen(el('manuscript-brew-toggle'), 'click', () => { setBrewing(!showing || hub.currentStyle().page_layout !== 'rulebook' || view.reading || view.insightsOpen || view.outlineOpen || view.diffOpen); });
      listen(el('manuscript-brew-close'), 'click', () => { setBrewing(false); });
      listen(el('manuscript-brew-view'), 'click', () => {
        previewOnly = !previewOnly;
        const button = el('manuscript-brew-view');
        button.textContent = previewOnly ? t('Show source') : t('Show preview');
        button.setAttribute('aria-pressed', previewOnly ? 'true' : 'false');
        renderBrew();
      });
      listen(el('manuscript-brew-print'), 'click', () => { hub.printBook(); });
      listen(el('manuscript-brew-snippet'), 'change', event => {
        const key = event.target.value; event.target.value = '';
        insertSnippet(snippets[key]);
      });
      listen(el('manuscript-brew-map'), 'change', event => {
        const path = event.target.value; event.target.value = '';
        const figure = (view.figures || []).find(row => row.path === path);
        if (figure) insertSnippet(`![[${figure.path}|${String(figure.label || 'Map').replace(/[\[\]|\r\n]/g, ' ')}]]\n`);
      });
      listen(el('manuscript-brew-theme'), 'change', event => { hub.setBookStyle({ page_theme: event.target.value }); });
    }

    function disposeBrew() {
      if (timer) deps.cancel(timer);
      timer = null;
    }
    const api = { setBrewing, renderBrew, scheduleBrew, bindBrew, disposeBrew };
    Object.assign(hub, api);
    return api;
  }
  return Object.freeze({ create, snippets });
}));
