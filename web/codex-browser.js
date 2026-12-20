/*
 * CartoVox Compendium browser.
 *
 * Lore may arrive through an imported project, so this module owns the inert
 * Markdown sanitization boundary as well as Compendium navigation and search.
 */
(function attachAtlasCodexBrowser(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCodexBrowser = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function codexBrowserModule() {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const MARKDOWN_ALLOWED_TAGS = new Set([
    'A', 'ARTICLE', 'B', 'BLOCKQUOTE', 'BR', 'CODE', 'DD', 'DEL', 'DETAILS',
    'DIV', 'DL', 'DT', 'EM', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6', 'HR', 'I',
    'LI', 'OL', 'P', 'PRE', 'S', 'SECTION', 'SPAN', 'STRONG', 'SUB', 'SUMMARY',
    'SUP', 'TABLE', 'TBODY', 'TD', 'TH', 'THEAD', 'TR', 'UL',
  ]);
  const MARKDOWN_ALLOWED_ATTRS = new Set([
    'href', 'title', 'class', 'align', 'colspan', 'rowspan', 'open',
  ]);
  // Markdown never carries an image through the sanitizer. A figure is
  // restored out of band, like a wiki link or an action, from a record this
  // exact render supplied -- and even then only from this studio's own world
  // files: a plate, a city plan, a style sheet. Imported writing cannot pull
  // in a remote image, and a placeholder in imported text stays inert.
  const MARKDOWN_FIGURE_LINK_PREFIX = '#atlas-figure-';
  const SAFE_IMAGE_SRC = /^\/api\/worlds\/[A-Za-z0-9_-]+\/(file|plate-preview|styles)\//;

  function isSafeImageSrc(value) {
    const src = String(value || '').trim();
    return !/[\u0000-\u001f\u007f]/.test(src) && SAFE_IMAGE_SRC.test(src);
  }
  const MARKDOWN_DROP_CONTENT_TAGS = new Set([
    'EMBED', 'IFRAME', 'MATH', 'NOSCRIPT', 'OBJECT', 'SCRIPT', 'STYLE', 'SVG',
    'TEMPLATE',
  ]);
  const SAFE_URL_SCHEME = /^(https?:|mailto:|#)/i;
  const MARKDOWN_WIKI_LINK_PREFIX = '#atlas-wikilink-';
  const MARKDOWN_ACTION_LINK_PREFIX = '#atlas-action-';
  const CODEX_ACTION_TIPS = Object.freeze({
    'apply-name-batch': 'Apply the suggested replacements to the names in this batch.',
    'lock-name': 'Keep this name for the feature and protect it from automatic changes.',
    'preview-name': 'Preview the suggested name for this feature.',
    'restore-name': 'Give the released name to a feature in the rebuilt world.',
    'restore-entry': 'Move the recovered lore to another entry in this world.',
    'open-book-chapter': 'Open the linked chapter in the Manuscript editor.',
    'name-meaning': 'Record what this feature’s name means.',
    'name-since': 'Record the year this feature took its present name.',
    'name-by-meaning': 'Find a name for this feature from a meaning you choose.',
    'open-market-price-input': 'Edit the currency or lot size used to calculate this market price.',
    'open-market-route-editor': 'Open the road drawing tool on the world map.',
  });

  function isSafeMarkdownHref(value) {
    const href = String(value || '').trim();
    // Reject embedded ASCII controls before checking the scheme. Browsers have
    // historically disagreed about whether controls in schemes are ignored.
    return !/[\u0000-\u001f\u007f]/.test(href) && SAFE_URL_SCHEME.test(href);
  }

  /* Compendium pages that read the lore the world record leaves out
     (world/manager.py DEFERRED_LORE): the trade page, and Names and
     descriptions, which lists the trade as one of its entries. The old
     descriptions id still names that sheet. */
  const LORE_DETAIL_VIEWS = new Set(['trade', 'descriptions', 'renames']);

  /* Compendium pages drawn from the name registry's records, which the
     world record leaves out (`name_registry_deferred`): the naming studio,
     Rename everything and the descriptions sheet's settlements. Any other
     page reads them in the background, for its rename and meaning buttons. */
  const NAME_REGISTRY_VIEWS = new Set(['names', 'renames', 'descriptions']);

  function create(context = {}) {
    const doc = context.document || {};
    const state = context.state || {};
    const elements = context.elements || {};
    const markdownParser = context.marked;
    const DOMParserClass = context.DOMParser;
    const escapeHtml = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
    const renderers = context.renderers || {};
    const renderLands = context.renderLands || (() => {});
    const showAuthorQuestionOnMap =
      context.showAuthorQuestionOnMap || (() => {});
    const handleInlineAnswer = context.handleInlineAnswer || (() => false);
    const openAuthorQuestionEditor =
      context.openAuthorQuestionEditor || (() => {});
    const announce = context.announce || (() => {});
    const openExternal = context.openExternal || (() => {});
    const switchTab = context.switchTab || (() => {});
    const decorateRenames = context.decorateRenames || (() => 0);
    // Edit buttons and whose-words markers beside the entries a page heads
    // (web/codex-edit.js), set in front of the rename chips.
    const decorateEdits = context.decorateEdits || (() => 0);
    const fetcher = context.fetch;
    const FileReaderClass = context.FileReader;
    const ownedListeners = [];
    let initialized = false;
    // Imported pages' titles and other names, by the name a link writes
    // (world/lore_import.py alias_index): [[the Ford]] opens Ashford's page.
    // Read once a world and again after the imported lore changes; a link
    // rendered before they arrive is marked when they do.
    let aliases = { world: null, names: null, pending: null };

    function aliasKey(title) {
      return String(title || '').split('|')[0].split('#')[0].trim()
        .replace(/\s+/g, ' ').toLowerCase();
    }

    function aliasNames() {
      return aliases.world === state.activeWorldId ? aliases.names : null;
    }

    function loadAliases() {
      const world = state.activeWorldId;
      if (!world || typeof fetcher !== 'function') return Promise.resolve(null);
      if (aliases.world === world && (aliases.names || aliases.pending)) {
        return aliases.pending || Promise.resolve(aliases.names);
      }
      const ticket = { world, names: null, pending: null };
      aliases = ticket;
      ticket.pending = Promise.resolve()
        .then(() => fetcher(`/api/worlds/${encodeURIComponent(world)}/lore-import`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ action: 'aliases' }),
        }))
        .then(response => (response?.ok ? response.json() : null))
        .catch(() => null)
        .then(data => {
          ticket.names = data?.aliases || {};
          ticket.pending = null;
          return ticket.names;
        });
      return ticket.pending;
    }

    function forgetAliases() {
      aliases = { world: null, names: null, pending: null };
    }

    function aliasFor(title) {
      const row = aliasNames()?.[aliasKey(title)];
      return row && !row.ambiguous ? row : null;
    }

    // A link to another name of an imported page says whose name it is.
    function markAliasLinks(root) {
      root?.querySelectorAll?.('[data-wikilink]')?.forEach?.(link => {
        const title = link.getAttribute('data-wikilink');
        const row = aliasFor(title);
        if (!row) return;
        link.setAttribute('data-wikilink-page', row.title);
        if (aliasKey(row.title) !== aliasKey(title)) {
          link.classList?.add?.('is-alias');
          link.setAttribute('title', t('Another name for {name}', { name: row.title }));
        }
      });
    }

    function openAlias(row) {
      if (row.entity && typeof context.openGazetteer === 'function') {
        context.openGazetteer(row.entity);
      } else if (typeof context.openImportedPage === 'function') {
        context.openImportedPage(row.batch, row.page);
      } else {
        return false;
      }
      return true;
    }

    function listen(target, type, handler, options) {
      if (!target || typeof target.addEventListener !== 'function') return;
      target.addEventListener(type, handler, options);
      ownedListeners.push({ target, type, handler, options });
    }

    function codexNavLinks() {
      return typeof doc.querySelectorAll === 'function'
        ? doc.querySelectorAll('.codex-nav-link') : [];
    }

    /* The one World reference page (UF20) merged World charts, World facts
       and the Physical dossier into three sections of a single page. The old
       names still arrive from links written before the merge, from the tour,
       from a saved Back entry and from search results; each opens the merged
       page at the section it meant. */
    const WORLD_REFERENCE_VIEWS = Object.freeze({
      charts: 'charts', world_facts: 'facts', raw_dossier: 'dossier',
    });
    function worldReferenceSection(view) {
      return WORLD_REFERENCE_VIEWS[String(view)] || '';
    }

    function selectView(view, section = '') {
      const merged = worldReferenceSection(view);
      if (merged) {
        state.codexWorldSection = merged;
        view = 'world';
      } else if (view === 'world') {
        state.codexWorldSection = section || '';
      }
      // Describe everything now lives on the Names and descriptions sheet.
      if (view === 'descriptions') view = 'renames';
      state.activeCodexView = view;
      // Navigation starts a new page. Content refreshes (searches, edits,
      // lazy data) do not pass here, so they retain the reader's position.
      if (elements.dossierContent) elements.dossierContent.scrollTop = 0;
      if (view === 'lands') state.activeLandRegionId = null;
      if (view === 'species') state.activeSpeciesEntry = null;
      codexNavLinks().forEach(link => link.classList.toggle(
        'active', link.dataset.view === view));
    }

    // The inert document loads no images and runs no scripts. Dangerous nodes
    // are removed before any child is connected to the live page.
    function sanitizeMarkdownFragment(html) {
      if (typeof DOMParserClass !== 'function') {
        throw new Error(t('The Compendium Markdown parser is unavailable.'));
      }
      const inert = new DOMParserClass().parseFromString(
        String(html), 'text/html');
      inert.body.querySelectorAll('*').forEach(node => {
        const tag = String(node.localName || node.tagName).toUpperCase();
        const isHtmlElement =
          node.namespaceURI === 'http://www.w3.org/1999/xhtml';
        if (!isHtmlElement || !MARKDOWN_ALLOWED_TAGS.has(tag)) {
          if (MARKDOWN_DROP_CONTENT_TAGS.has(tag)) {
            node.remove();
            return;
          }
          // Preserve readable text while dropping what the element can do.
          node.replaceWith(...node.childNodes);
          return;
        }
        [...node.attributes].forEach(attribute => {
          const name = attribute.name.toLowerCase();
          if (!MARKDOWN_ALLOWED_ATTRS.has(name)) {
            node.removeAttribute(attribute.name);
            return;
          }
          if (name === 'href'
              && (tag !== 'A' || !isSafeMarkdownHref(attribute.value))) {
            node.removeAttribute(attribute.name);
            return;
          }

          if (['align', 'colspan', 'rowspan'].includes(name)
              && !['TD', 'TH'].includes(tag)) {
            node.removeAttribute(attribute.name);
          }
          if (name === 'open' && tag !== 'DETAILS') {
            node.removeAttribute(attribute.name);
          }
        });
      });
      return inert.body;
    }

    function restoreTrustedWikiLinks(fragment, wikiTargets) {
      fragment.querySelectorAll(
        `a[href^="${MARKDOWN_WIKI_LINK_PREFIX}"]`).forEach(link => {
        const href = link.getAttribute('href') || '';
        const match = href.match(/^#atlas-wikilink-(\d+)$/);
        const title = match ? wikiTargets[Number(match[1])] : undefined;
        if (title === undefined) {
          // Raw imported HTML cannot mint an app action. Only targets collected
          // from [[wiki syntax]] in this render are promoted.
          link.removeAttribute('href');
          return;
        }
        link.setAttribute('href', '#');
        link.classList.add('wikilink');
        link.setAttribute('data-wikilink', title);
        link.setAttribute('data-tip', t('Look up {name} in this world’s lore and places.', {name: title}));
      });
    }

    function restoreTrustedActions(fragment, actionTargets = []) {
      fragment.querySelectorAll(
        `a[href^="${MARKDOWN_ACTION_LINK_PREFIX}"]`).forEach(link => {
        const href = link.getAttribute('href') || '';
        const match = href.match(/^#atlas-action-(\d+)$/);
        const action = match ? actionTargets[Number(match[1])] : undefined;
        const uiAction = String(action?.uiAction || '');
        const entityId = action?.entityId;
        const validEntity = uiAction === 'restore-name'
          ? String(action?.nameSuggestion ?? '').trim()
          : !['lock-name', 'preview-name', 'name-meaning', 'name-since', 'name-by-meaning'].includes(uiAction)
            || (entityId !== undefined && String(entityId).trim());
        if (!Object.hasOwn(CODEX_ACTION_TIPS, uiAction) || !validEntity) {
          // A placeholder present in imported Markdown is inert unless this
          // exact render supplied the corresponding trusted action record.
          link.removeAttribute('href');
          return;
        }
        const button = doc.createElement('button');
        button.type = 'button';
        button.className = link.getAttribute('class') || '';
        button.setAttribute('data-ui-action', uiAction);
        button.setAttribute('data-tip', t(CODEX_ACTION_TIPS[uiAction]));
        if (entityId !== undefined) {
          button.setAttribute('data-entity-id', String(entityId));
        }
        if (action.nameSuggestion !== undefined) {
          button.setAttribute(
            'data-name-suggestion', String(action.nameSuggestion));
        }
        button.append(...link.childNodes);
        link.replaceWith(button);
      });
    }

    function restoreTrustedFigures(fragment, figureTargets = []) {
      fragment.querySelectorAll(
        `a[href^="${MARKDOWN_FIGURE_LINK_PREFIX}"]`).forEach(link => {
        const href = link.getAttribute('href') || '';
        const match = href.match(/^#atlas-figure-(\d+)$/);
        const figure = match ? figureTargets[Number(match[1])] : undefined;
        if (!figure || !isSafeImageSrc(figure.src)) {
          link.removeAttribute('href');
          return;
        }
        const holder = doc.createElement('figure');
        holder.className = 'codex-figure';
        const image = doc.createElement('img');
        image.setAttribute('src', String(figure.src));
        image.setAttribute('alt', String(figure.alt || ''));
        image.setAttribute('loading', 'lazy');
        holder.append(image);
        if (figure.caption) {
          const caption = doc.createElement('figcaption');
          caption.textContent = String(figure.caption);
          holder.append(caption);
        }
        const paragraph = link.parentElement;
        if (paragraph && paragraph.tagName === 'P' && paragraph.childNodes.length === 1) {
          paragraph.replaceWith(holder);
        } else {
          link.replaceWith(holder);
        }
      });
    }

    function parseWikiLinks(markdownText, wikiTargets = []) {
      if (!markdownText) return '';
      return markdownText.replace(/\[\[(.*?)\]\]/g, (match, title) => {
        if (!String(title).trim()) return '—';
        const index = wikiTargets.push(String(title)) - 1;
        return `<a href="${MARKDOWN_WIKI_LINK_PREFIX}${index}">${
          escapeHtml(title)}</a>`;
      });
    }

    function renderMarkdownInto(target, markdownText, trustedActions = [],
                                trustedFigures = []) {
      if (!target) return;
      target.replaceChildren();
      if (!markdownParser || typeof markdownParser.parse !== 'function') {
        // No vendored parser: show source rather than pretending to render it.
        target.textContent = String(markdownText || '');
        return;
      }
      const wikiTargets = [];
      const rendered = markdownParser.parse(
        parseWikiLinks(markdownText, wikiTargets));
      const fragment = sanitizeMarkdownFragment(rendered);
      restoreTrustedWikiLinks(fragment, wikiTargets);
      restoreTrustedActions(fragment, trustedActions);
      restoreTrustedFigures(fragment, trustedFigures);
      markSecrets(fragment);
      if (wikiTargets.length) {
        if (aliasNames()) markAliasLinks(fragment);
        else loadAliases().then(() => markAliasLinks(target));
      }
      target.append(...fragment.childNodes);
    }

    /* A "> [!secret]" quote is a secret block (world/lore_scope.py
       split_secrets): framed apart and said to be the author's alone, the
       marker itself left out. */
    function markSecrets(fragment) {
      for (const quote of fragment.querySelectorAll?.('blockquote') || []) {
        const first = quote.querySelector('p');
        const text = first?.firstChild;
        if (!text || text.nodeType !== 3 || !/^\s*\[!secret\][+-]?/i.test(text.nodeValue)) continue;
        text.nodeValue = text.nodeValue.replace(/^\s*\[!secret\][+-]?[ \t]*/i, '');
        quote.classList.add('lore-secret');
        const label = quote.ownerDocument.createElement('p');
        label.className = 'lore-secret-label';
        label.textContent = t('Secret: only you see this. Players and readers never get it.');
        quote.prepend(label);
      }
    }

    function searchMarkdownSnippets(markdownText, query) {
      const lines = String(markdownText || '').split('\n');
      const needle = String(query || '').toLowerCase();
      const indexes = lines.map(
        (line, index) => line.toLowerCase().includes(needle) ? index : -1)
        .filter(index => index >= 0).slice(0, 24);
      if (!indexes.length) return 'No matches in this Lore section.';
      const selected = new Set();
      for (const index of indexes) {
        let section = index;
        while (section >= 0 && !/^##?\s/.test(lines[section])) section -= 1;
        if (section >= 0) selected.add(section);
        for (let row = Math.max(0, index - 1);
          row <= Math.min(lines.length - 1, index + 2); row += 1) {
          selected.add(row);
        }
      }
      const ordered = [...selected].sort((left, right) => left - right);
      const output = [];
      let previous = -2;
      ordered.forEach(index => {
        if (index > previous + 1 && output.length) output.push('', '---', '');
        output.push(lines[index]);
        previous = index;
      });
      return output.join('\n');
    }

    /* The page is drawn again when the world record arrives or changes (a
       rename, an edit, the markets read late), often while the author is on
       one of its buttons; the keyboard keeps its place through it
       (shared-helpers.js keepFocus). */
    function renderActiveCodexView() {
      const keep = globalThis.AtlasHelpers?.keepFocus;
      const page = elements.dossierContent;
      if (keep && page) keep(page, drawActiveCodexView);
      else drawActiveCodexView();
    }

    function showWorldChoice(opening) {
      const page = elements.dossierContent;
      if (opening) {
        const name = state.savedWorlds?.find(world => world.id === opening)?.name;
        const label = name ? t('Opening {name}…', { name }) : t('Opening world…');
        page.innerHTML = `<div class="write-welcome" data-write-opening role="status">${escapeHtml(label)}</div>`;
        return;
      }
      const last = context.continueWorld();
      const label = key => escapeHtml(t(key));
      page.innerHTML = `
        <section class="write-welcome" aria-labelledby="write-question">
          <div class="eyebrow">${label('Write')} &nbsp; / &nbsp; ${label('Compendium')}</div>
          <h1 id="write-question">${label('Which world are you writing in?')}</h1>
          <p>${label('Your notes, timeline and manuscript stay with the world you choose.')}</p>
          ${last ? `<div class="write-recent">
            ${last.thumbnail ? `<img src="${escapeHtml(last.thumbnail)}" alt="">` : ''}
            <div><div class="eyebrow">${label('Last opened')}</div><strong>${escapeHtml(last.name)}</strong></div>
            <button type="button" class="btn btn-primary" data-write-open data-tip="${label('Open this world in the Compendium.')}">${label('Write in this world')} <span aria-hidden="true">→</span></button>
          </div>` : ''}
          <div class="btn-row">
            <button type="button" class="btn ${last ? 'btn-ghost' : 'btn-primary'}" data-write-library
              data-tip="${label('Open the Library and show your saved worlds.')}">${label('Open Library')}</button>
            <button type="button" class="btn btn-ghost" data-write-new
              data-tip="${label('Choose how to begin')}">${label('New world')}</button>
          </div>
        </section>`;
      const image = page.querySelector('img');
      if (image) image.addEventListener('error', () => image.remove(), { once: true });
      page.querySelector('[data-write-library]').onclick = () => switchTab('archive');
      page.querySelector('[data-write-new]').onclick = () => switchTab('explorer');
      const resume = page.querySelector('[data-write-open]');
      if (resume) resume.onclick = async () => {
        showWorldChoice(last.id);
        try { await context.openForWriting(last.id); }
        finally {
          if (page.querySelector('[data-write-opening]')) renderActiveCodexView();
        }
      };
    }

    function drawActiveCodexView() {
      let view = state.activeCodexView;
      // A page restored or reached from outside may still name a separate
      // reference page; the merged page answers for it.
      if (worldReferenceSection(view)) {
        selectView(view);
        view = state.activeCodexView;
      }
      const world = state.activeWorldData;
      const lore = world?.lore || null;
      const dossier = world?.dossier_markdown || null;
      // A background startup preload isn't a selection. An explicit open,
      // however, can show its map well before the writing has arrived.
      const opening = state.openingWorldId !== state.quietWorldId && state.openingWorldId;
      const waiting = opening && (opening !== state.activeWorldId || (!lore && !dossier));
      const choosing = Boolean(context.continueWorld && (waiting || !state.activeWorldId || state.quietWorldId === state.activeWorldId));
      elements.dossierContent?.closest?.('.dossier-layout')?.classList.toggle('is-choosing-world', choosing);
      if (choosing) {
        showWorldChoice(waiting ? opening : null);
        return;
      }

      // The trade pages read the markets and the trade, which the world
      // record leaves out; they are read the first time one opens.
      if (world?.lore_deferred?.length && LORE_DETAIL_VIEWS.has(view) && fetcher) {
        elements.dossierContent?.setAttribute?.('aria-busy', 'true');
        const Helpers = globalThis.AtlasHelpers;
        Helpers.loreDetail(state, { fetch: fetcher }).catch(error => {
          // The page says what it has; the prompts stand in for the rest.
          console.warn('The world’s markets and trade could not be read:', error);
          if (world.lore_deferred) delete world.lore_deferred;
        }).finally(() => {
          elements.dossierContent?.removeAttribute?.('aria-busy');
          if (state.activeWorldData === world && state.activeCodexView === view) renderActiveCodexView();
        });
        return;
      }
      if (world?.name_registry_deferred && fetcher) {
        const Helpers = globalThis.AtlasHelpers;
        const waiting = NAME_REGISTRY_VIEWS.has(view);
        if (waiting) elements.dossierContent?.setAttribute?.('aria-busy', 'true');
        const read = Helpers.nameRegistry(state, { fetch: fetcher }).catch(error => {
          console.warn('The world’s names could not be read:', error);
          if (world.name_registry_deferred) delete world.name_registry_deferred;
        });
        if (waiting) {
          read.finally(() => {
            elements.dossierContent?.removeAttribute?.('aria-busy');
            if (state.activeWorldData === world && state.activeCodexView === view) renderActiveCodexView();
          });
          return;
        }
      }
      if (world) context.primeGazetteer?.();
      // A route or saved view can still name the retired Realms & geopolitics
      // page; it opens the gazetteer's realm shelf instead.
      if (view === 'realms') {
        state.activeCodexView = 'gazetteer';
        context.browseGazetteerKind?.('realms');
        return;
      }
      if (view === 'timeline') { context.renderHistory(); return; }
      // The World reference page: charts, facts and the physical dossier in
      // place, the section an old door named at the top (web/world-reference.js).
      if (view === 'world') {
        if (!state.activeWorldId) {
          elements.dossierContent.innerHTML = `
            <div class="empty-state">
              <p data-i18n="Open a world to write its Compendium.">Open a world to write its Compendium.</p>
            </div>
          `;
          return;
        }
        let markdown = dossier
          || '# World Physical Dossier\n\nNo physical dossier available.';
        if (state.codexSearchQuery) {
          markdown = `# Search results for "${state.codexSearchQuery}"\n\n`
            + searchMarkdownSnippets(markdown, state.codexSearchQuery);
        }
        context.renderWorldReference?.({ dossierMarkdown: markdown });
        return;
      }
      // Maps are read by era: the world as built, or the Chronicle's eras
      // with the map each is read on and its own events.
      if (view === 'maps') { context.renderMaps?.(); return; }
      if (view === 'lore_import') { context.renderLoreImport?.(); return; }
      // The author's pages no other view shows (web/live-vault.js).
      if (view === 'your_pages') { context.renderYourPages?.(); return; }
      // The author's lore by category and scope renders itself: it is a set
      // of forms as much as a page (web/lore-catalog.js).
      if (view === 'lore') { context.renderLoreCatalog?.(); return; }
      if (view === 'lands') {
        renderLands();
        return;
      }
      if (view === 'gazetteer') {
        context.renderGazetteer?.();
        return;
      }
      if (view === 'relations') {
        context.renderRelationsGraph?.();
        return;
      }
      if (view === 'tags') {
        context.renderTags?.();
        return;
      }
      if (view === 'companion') {
        context.renderReaderPacket?.();
        return;
      }
      if (view === 'impact') {
        context.renderNarrativeImpact?.();
        return;
      }
      // Renders itself: the markdown pipeline sanitises inputs and buttons
      // away, which is right for untrusted lore and wrong for a form.
      if (view === 'renames') {
        context.renderBulkRename?.();
        return;
      }
      if (view === 'descriptions') {
        context.renderBulkRename?.();
        return;
      }
      // Cultures and sub-languages: a tree of buttons, so not the markdown page.
      if (view === 'cultures' && context.renderCultureTree) {
        context.renderCultureTree();
        return;
      }
      // Species and creatures: a list that opens its own pages.
      if (view === 'species') {
        context.renderSpecies?.();
        return;
      }
      // A world's tongues root by root: renders itself for the same reason.
      if (view === 'lexicon') {
        context.renderLexicon?.();
        return;
      }
      if (!lore && !dossier && view !== 'names') {
        elements.dossierContent.innerHTML = `
          <div class="empty-state">
            <p data-i18n="Open a world to write its Compendium.">Open a world to write its Compendium.</p>
          </div>
        `;
        return;
      }

      let markdown = '';
      let trustedActions = [];
      let trustedFigures = [];
      if (!lore && view !== 'names') {
        markdown = dossier
          || '# World Physical Dossier\n\nNo physical dossier available.';
      } else {
        const renderer = renderers[view];
        const result = typeof renderer === 'function'
          ? renderer(lore, world) : '';
        if (result && typeof result === 'object') {
          markdown = String(result.markdown || '');
          trustedActions = Array.isArray(result.actions) ? result.actions : [];
          trustedFigures = Array.isArray(result.figures) ? result.figures : [];
        } else {
          markdown = String(result || '');
        }
      }
      if (state.codexSearchQuery) {
        markdown = `# Search results for "${state.codexSearchQuery}"\n\n`
          + searchMarkdownSnippets(markdown, state.codexSearchQuery);
      }
      renderMarkdownInto(elements.dossierContent, markdown, trustedActions,
        trustedFigures);
      // Every heading that names a renameable thing gets its rename chip.
      decorateRenames(elements.dossierContent);
      decorateEdits(elements.dossierContent, view);
      // The Overview's front page: the map, a featured realm, recent changes.
      context.decoratePage?.(elements.dossierContent, view);
    }

    function openCodexArticle(title) {
      const lore = state.activeWorldData?.lore;
      if (!lore) return;
      const normalized = String(title || '').toLowerCase();
      const byName = (rows, key = 'name') => (rows || []).find(row =>
        String(row?.[key] || '').toLowerCase() === normalized);
      if (byName(lore.realms)) {
        // A realm's long-form geopolitics section is retired: its own
        // gazetteer page says more, so the name opens that page.
        if (typeof context.openGazetteerName === 'function') context.openGazetteerName(title);
        else searchCodex(title);
        return;
      }
      if (byName(lore.cultures)) {
        selectView('cultures');
        renderActiveCodexView();
        return;
      }
      // A faith's name opens its page in the Gazetteer, which holds the
      // tenets, sites and realms the Religions tab summarises.
      const faith = byName(lore.religions);
      if (faith) {
        context.openGazetteer?.(`religions:${faith.id}`);
        return;
      }
      if (byName(lore.places_of_power)) {
        selectView('places_of_power');
        renderActiveCodexView();
        return;
      }
      // Settlements, rivers, ranges, seas and the rest have no lore page of
      // their own; the gazetteer answers for them, capitals included.
      const gazetteerId = context.resolveGazetteer?.(title);
      if (gazetteerId) {
        context.openGazetteer?.(gazetteerId);
        return;
      }
      if (byName(lore.realms, 'capital') || byName(lore.cultures, 'primary_hearth')) {
        if (typeof context.openGazetteerName === 'function') context.openGazetteerName(title);
        else searchCodex(title);
        return;
      }
      // Another name of an imported page opens that page, or the world's
      // own entry it was merged with.
      const alias = aliasFor(title);
      if (alias && openAlias(alias)) return;
      if (!aliasNames() && typeof fetcher === 'function' && state.activeWorldId) {
        const world = state.activeWorldId;
        loadAliases().then(() => {
          if (state.activeWorldId !== world) return;
          const row = aliasFor(title);
          if (!(row && openAlias(row))) searchCodex(title);
        });
        return;
      }
      searchCodex(title);
    }

    function searchCodex(title) {
      if (elements.codexSearchInput) {
        elements.codexSearchInput.value = String(title || '');
        state.codexSearchQuery = String(title || '').toLowerCase();
        renderActiveCodexView();
      }
    }

    function openCodexView(view, options = {}) {
      // Realms & geopolitics is retired into the gazetteer: any old link to
      // it lands on the realm shelf, where each realm has its own page.
      if (view === 'realms') {
        selectView('gazetteer');
        const shown = switchTab('dossier');
        const browse = () => context.browseGazetteerKind?.('realms');
        if (shown && typeof shown.then === 'function') return shown.then(browse);
        browse();
        return shown;
      }
      selectView(view, options.section || '');
      // Links also appear outside Write. Route to the workspace before its tab
      // handler renders the selected page instead of updating hidden content.
      return switchTab('dossier');
    }

    function writingStatus(message, isError = false) {
      if (!elements.writingImportStatus) return;
      elements.writingImportStatus.textContent = message;
      elements.writingImportStatus.classList?.toggle('is-error', isError);
    }

    function writingFileData(file) {
      return new Promise((resolve, reject) => {
        if (!FileReaderClass) {
          reject(new Error(t('This browser cannot read local writing files.')));
          return;
        }
        const reader = new FileReaderClass();
        reader.onload = () => resolve(String(reader.result || ''));
        reader.onerror = () => reject(new Error(t('The selected file could not be read.')));
        reader.readAsDataURL(file);
      });
    }

    function openWritingExport(target) {
      if (!state.activeWorldId) {
        announce(
          'unavailable', t('{target} export needs a saved world', { target }),
          t('Generate or open a committed world before creating a transfer.'));
        return;
      }
      openExternal(
        `/api/worlds/${state.activeWorldId}/export/${target.toLowerCase()}`,
        '_blank');
    }

    async function importWritingFile(file) {
      if (!state.activeWorldId) {
        announce(
          'unavailable', t('Writing import needs a saved world'),
          t('Generate or open a committed world before bringing writing into CartoVox.'));
        return;
      }
      if (!file || typeof fetcher !== 'function') return;
      const source = String(elements.writingImportSource?.value || 'scrivener');
      writingStatus(t('Importing {name}…', { name: file.name }));
      if (elements.btnImportWriting) elements.btnImportWriting.disabled = true;
      try {
        const dataUrl = await writingFileData(file);
        const response = await fetcher(
          `/api/worlds/${state.activeWorldId}/writing/import`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({source, filename:file.name, data_url:dataUrl}),
          });
        const payload = await response.json();
        if (!response.ok) throw new Error(payload.error || t('Writing import failed.'));
        writingStatus(
          t('Imported as {page}; the original was preserved.', { page: payload.imported.codex_page }));
        announce(
          'success', t('Writing imported'),
          t('{name} is now an author-owned Compendium page and will survive regeneration.', { name: file.name }));
      } catch (error) {
        writingStatus(error?.message || t('Writing import failed.'), true);
      } finally {
        if (elements.btnImportWriting) elements.btnImportWriting.disabled = false;
        if (elements.writingImportFile) elements.writingImportFile.value = '';
      }
    }

    function setupCodexBrowser() {
      if (initialized) return controller;
      initialized = true;
      codexNavLinks().forEach(link => {
        listen(link, 'click', event => {
          event.preventDefault();
          // A section chosen from the list opens whole, not on whatever one
          // entry an Edit button last narrowed it to.
          context.navigated?.(link.dataset.view);
          selectView(link.dataset.view, link.dataset.section || '');
          renderActiveCodexView();
        });
      });
      /* Magic systems, pantheons and faction charts are lore entries: their
         doors sit under Your writing and open their editors in Your lore
         (UF23). The tongue studio opens on the Lexicon's tongue, where
         another tongue can be chosen. */
      const studios = doc.getElementById?.('codex-category-list');
      for (const button of studios?.querySelectorAll?.('[data-lore-structured]') || []) {
        listen(button, 'click', () => context.openLore?.({ structured: button.dataset.loreStructured }));
      }
      const tongueStudio = doc.getElementById?.('btn-open-tongue-studio');
      if (tongueStudio) {
        listen(tongueStudio, 'click', () => {
          context.openTongueStudio?.();
          context.navigated?.('lexicon');
          selectView('lexicon');
          renderActiveCodexView();
        });
      }
      // A page's own words are said when it is drawn, so a language chosen
      // while the Compendium is open draws it again.
      listen(doc.defaultView, 'atlas:interface-language-changed', () => {
        if (doc.getElementById?.('tab-dossier')?.classList?.contains('active')) {
          renderActiveCodexView();
        }
      });
      listen(elements.codexSearchInput, 'input', event => {
        state.codexSearchQuery = event.target.value.toLowerCase().trim();
        if (state.activeCodexView === 'lands') state.activeLandRegionId = null;
        if (state.activeCodexView === 'species') state.activeSpeciesEntry = null;
        renderActiveCodexView();
      });
      listen(elements.dossierContent, 'click', event => {
        if (state.activeCodexView === 'lore_import' && event.target?.closest?.('.wikilink')) { event.preventDefault(); return; }
        const internal = event.target?.closest?.('a[href^="#atlas-"]');
        if (internal && elements.dossierContent.contains(internal)) {
          event.preventDefault();
          const href = internal.getAttribute('href') || '';
          try {
            if (href.startsWith('#atlas-view-')) {
              openCodexView(decodeURIComponent(
                href.slice('#atlas-view-'.length)));
              return;
            }
            if (href === '#atlas-canon-place') {
              context.openCanonPlace?.();
              return;
            }
            // The author's lore: one entry, or a new one for the whole world.
            if (href === '#atlas-lore-new-world') {
              context.openLore?.({ compose: { scope: 'world' } });
              return;
            }
            if (href.startsWith('#atlas-lore-')) {
              context.openLore?.({ entry: decodeURIComponent(href.slice('#atlas-lore-'.length)) });
              return;
            }
            if (href.startsWith('#atlas-question-map-')) {
              showAuthorQuestionOnMap(decodeURIComponent(
                href.slice('#atlas-question-map-'.length)));
              return;
            }
            if (href.startsWith('#atlas-question-edit-')) {
              openAuthorQuestionEditor(decodeURIComponent(
                href.slice('#atlas-question-edit-'.length)));
              return;
            }
            const answer = href.match(/^#atlas-answer-(save|cancel|full)-(.+)$/);
            if (answer) {
              handleInlineAnswer(answer[1], decodeURIComponent(answer[2]));
              return;
            }
          } catch (_) { return; }
        }
        const link = event.target?.closest?.('[data-wikilink]');
        if (!link || !elements.dossierContent.contains(link)) return;
        event.preventDefault();
        openCodexArticle(link.getAttribute('data-wikilink'));
      });
      listen(elements.btnExportObsidianZip, 'click', () => {
        if (!state.activeWorldId) {
          announce(
            'unavailable', t('Obsidian export needs a saved world'),
            t('Generate or open a committed world before downloading its vault.'));
          return;
        }
        openExternal(`/api/worlds/${state.activeWorldId}/codex/zip`, '_blank');
      });
      listen(elements.btnExportScrivener, 'click', () => openWritingExport('Scrivener'));
      listen(elements.btnExportEllipsus, 'click', () => openWritingExport('Ellipsus'));
      listen(elements.btnImportWriting, 'click', () => {
        if (!state.activeWorldId) {
          announce(
            'unavailable', t('Writing import needs a saved world'),
            t('Generate or open a committed world before bringing writing into CartoVox.'));
          return;
        }
        elements.writingImportFile?.click?.();
      });
      listen(elements.writingImportFile, 'change', event => {
        const file = event.target?.files?.[0];
        if (file) return importWritingFile(file);
      });
      return controller;
    }

    function dispose() {
      while (ownedListeners.length) {
        const listener = ownedListeners.pop();
        listener.target.removeEventListener?.(
          listener.type, listener.handler, listener.options);
      }
      initialized = false;
    }

    const controller = Object.freeze({
      init: setupCodexBrowser,
      render: renderActiveCodexView,
      dispose,
      openArticle: openCodexArticle,
      openView: openCodexView,
      aliasesChanged: forgetAliases,
      renderMarkdown: renderMarkdownInto,
      worldSectionFor: worldReferenceSection,
      parseWikiLinks,
      restoreActions: restoreTrustedActions,
      restoreFigures: restoreTrustedFigures,
      searchSnippets: searchMarkdownSnippets,
      sanitize: sanitizeMarkdownFragment,
    });
    return controller;
  }

  return { create, isSafeMarkdownHref, isSafeImageSrc };
}));
