/*
 * CartoVox Codex browser.
 *
 * Lore may arrive through an imported project, so this module owns the inert
 * Markdown sanitization boundary as well as Codex navigation and search.
 */
(function attachAtlasCodexBrowser(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCodexBrowser = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function codexBrowserModule() {
  'use strict';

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
  const TRUSTED_CODEX_ACTIONS = new Set(['apply-name-batch', 'lock-name', 'restore-name', 'restore-entry', 'name-meaning', 'name-by-meaning']);

  function isSafeMarkdownHref(value) {
    const href = String(value || '').trim();
    // Reject embedded ASCII controls before checking the scheme. Browsers have
    // historically disagreed about whether controls in schemes are ignored.
    return !/[\u0000-\u001f\u007f]/.test(href) && SAFE_URL_SCHEME.test(href);
  }

  function create(context = {}) {
    const doc = context.document || {};
    const state = context.state || {};
    const elements = context.elements || {};
    const markdownParser = context.marked;
    const DOMParserClass = context.DOMParser;
    const escapeHtml = context.escapeHtml || (value => String(value ?? ''));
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
    const fetcher = context.fetch;
    const FileReaderClass = context.FileReader;
    const ownedListeners = [];
    let initialized = false;

    function listen(target, type, handler, options) {
      if (!target || typeof target.addEventListener !== 'function') return;
      target.addEventListener(type, handler, options);
      ownedListeners.push({ target, type, handler, options });
    }

    function codexNavLinks() {
      return typeof doc.querySelectorAll === 'function'
        ? doc.querySelectorAll('.codex-nav-link') : [];
    }

    function selectView(view) {
      state.activeCodexView = view;
      if (view === 'lands') state.activeLandRegionId = null;
      codexNavLinks().forEach(link => link.classList.toggle(
        'active', link.dataset.view === view));
    }

    // The inert document loads no images and runs no scripts. Dangerous nodes
    // are removed before any child is connected to the live page.
    function sanitizeMarkdownFragment(html) {
      if (typeof DOMParserClass !== 'function') {
        throw new Error('The Codex Markdown parser is unavailable.');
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
          : !['lock-name', 'name-meaning', 'name-by-meaning'].includes(uiAction)
            || (entityId !== undefined && String(entityId).trim());
        if (!TRUSTED_CODEX_ACTIONS.has(uiAction) || !validEntity) {
          // A placeholder present in imported Markdown is inert unless this
          // exact render supplied the corresponding trusted action record.
          link.removeAttribute('href');
          return;
        }
        const button = doc.createElement('button');
        button.type = 'button';
        button.className = link.getAttribute('class') || '';
        button.setAttribute('data-ui-action', uiAction);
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
      target.append(...fragment.childNodes);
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

    function renderActiveCodexView() {
      const view = state.activeCodexView;
      const world = state.activeWorldData;
      const lore = world?.lore || null;
      const dossier = world?.dossier_markdown || null;

      if (world) context.primeGazetteer?.();
      if (view === 'lore_import') { context.renderLoreImport?.(); return; }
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
        context.renderBulkDescribe?.();
        return;
      }
      if (!lore && !dossier) {
        elements.dossierContent.innerHTML = `
          <div class="empty-state">
            <p>Open a world from Home, or build one in Create, to begin writing its codex.</p>
          </div>
        `;
        return;
      }

      let markdown = '';
      let trustedActions = [];
      let trustedFigures = [];
      if (view === 'raw_dossier' || !lore) {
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
    }

    function openCodexArticle(title) {
      const lore = state.activeWorldData?.lore;
      if (!lore) return;
      const normalized = String(title || '').toLowerCase();
      const byName = (rows, key = 'name') => (rows || []).find(row =>
        String(row?.[key] || '').toLowerCase() === normalized);
      if (byName(lore.realms)) {
        selectView('realms');
        renderActiveCodexView();
        return;
      }
      if (byName(lore.cultures)) {
        selectView('cultures');
        renderActiveCodexView();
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
      if (byName(lore.realms, 'capital')) {
        selectView('realms');
        renderActiveCodexView();
        return;
      }
      if (byName(lore.cultures, 'primary_hearth')) {
        selectView('cultures');
        renderActiveCodexView();
        return;
      }
      if (elements.codexSearchInput) {
        elements.codexSearchInput.value = String(title || '');
        state.codexSearchQuery = normalized;
        renderActiveCodexView();
      }
    }

    function openCodexView(view) {
      selectView(view);
      // Links also appear outside Write. Route to the workspace before its tab
      // handler renders the selected page instead of updating hidden content.
      switchTab('dossier');
    }

    function writingStatus(message, isError = false) {
      if (!elements.writingImportStatus) return;
      elements.writingImportStatus.textContent = message;
      elements.writingImportStatus.classList?.toggle('is-error', isError);
    }

    function writingFileData(file) {
      return new Promise((resolve, reject) => {
        if (!FileReaderClass) {
          reject(new Error('This browser cannot read local writing files.'));
          return;
        }
        const reader = new FileReaderClass();
        reader.onload = () => resolve(String(reader.result || ''));
        reader.onerror = () => reject(new Error('The selected file could not be read.'));
        reader.readAsDataURL(file);
      });
    }

    function openWritingExport(target) {
      if (!state.activeWorldId) {
        announce(
          'unavailable', `${target} export needs a saved world`,
          'Generate or open a committed world before creating a transfer.');
        return;
      }
      openExternal(
        `/api/worlds/${state.activeWorldId}/export/${target.toLowerCase()}`,
        '_blank');
    }

    async function importWritingFile(file) {
      if (!state.activeWorldId) {
        announce(
          'unavailable', 'Writing import needs a saved world',
          'Generate or open a committed world before bringing writing into CartoVox.');
        return;
      }
      if (!file || typeof fetcher !== 'function') return;
      const source = String(elements.writingImportSource?.value || 'scrivener');
      writingStatus(`Importing ${file.name}…`);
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
        if (!response.ok) throw new Error(payload.error || 'Writing import failed.');
        writingStatus(
          `Imported as ${payload.imported.codex_page}; the original was preserved.`);
        announce(
          'success', 'Writing imported',
          `${file.name} is now an author-owned Codex page and will survive regeneration.`);
      } catch (error) {
        writingStatus(error?.message || 'Writing import failed.', true);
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
          selectView(link.dataset.view);
          renderActiveCodexView();
        });
      });
      listen(elements.codexSearchInput, 'input', event => {
        state.codexSearchQuery = event.target.value.toLowerCase().trim();
        if (state.activeCodexView === 'lands') state.activeLandRegionId = null;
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
            'unavailable', 'Obsidian export needs a saved world',
            'Generate or open a committed world before downloading its vault.');
          return;
        }
        openExternal(`/api/worlds/${state.activeWorldId}/codex/zip`, '_blank');
      });
      listen(elements.btnExportScrivener, 'click', () => openWritingExport('Scrivener'));
      listen(elements.btnExportEllipsus, 'click', () => openWritingExport('Ellipsus'));
      listen(elements.btnImportWriting, 'click', () => {
        if (!state.activeWorldId) {
          announce(
            'unavailable', 'Writing import needs a saved world',
            'Generate or open a committed world before bringing writing into CartoVox.');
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
      renderMarkdown: renderMarkdownInto,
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
