/* Manuscript side panels: Plan, Find, Style, Checks and Trash.

   The panel shell (open/closed, which tab, the toolbar toggles) and every
   tab except World, which manuscript-world.js draws. Plan edits save on
   their own debounce and are flushed before any navigation; Style writes
   the book style and the local editor zoom; Checks runs the continuity
   report; Find searches the book and replaces within the open chapter. */
(function attachAtlasManuscriptPanels(root, factory) {
  const text = typeof module === 'object' && module.exports ? require('./manuscript-text.js') : root.AtlasManuscriptText;
  const design = typeof module === 'object' && module.exports ? require('./manuscript-design.js') : root.AtlasManuscriptDesign;
  const api = factory(text, design);
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasManuscriptPanels = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function manuscriptPanelsModule(Text, Design) {
  'use strict';

  const { chapterOutline, replaceAllLiteral, formatWords, styleToCss, SIDE_TABS, ZOOM_LEVELS } = Text;

  function create(ctx) {
    const { view, ids, hub, deps, el, listen } = ctx;
    const { document, escapeHtml, announceInteraction, requestTextInput, schedule, cancel } = deps;

    const api = (...args) => hub.api(...args);
    const manuscriptUrl = (...args) => hub.manuscriptUrl(...args);
    const runCommand = (...args) => hub.runCommand(...args);
    const currentBook = (...args) => hub.currentBook(...args);
    const currentStyle = (...args) => hub.currentStyle(...args);
    const flush = (...args) => hub.flush(...args);
    const openChapter = (...args) => hub.openChapter(...args);
    const rememberSide = (...args) => hub.rememberSide(...args);
    const rememberZoom = (...args) => hub.rememberZoom(...args);
    const rememberScreenFont = (...args) => hub.rememberScreenFont(...args);
    const render = (...args) => hub.render(...args);
    const renderWorld = (...args) => hub.renderWorld(...args);
    const renderInsights = (...args) => hub.renderInsights(...args);
    const renderTrash = (...args) => hub.renderTrash(...args);
    const replaceText = (...args) => hub.replaceText(...args);
    const buildReadView = (...args) => hub.buildReadView(...args);
    const setReading = (...args) => hub.setReading(...args);

    let detailsTimer = null;
    let detailsSavePromise = null;
    let detailsRevision = 0;
    let detailsSavedRevision = 0;
    let searchTimer = null;

    // ------------------------------------------------------------------
    // Panel shell
    // ------------------------------------------------------------------

    function setSideOpen(open, { remember = true } = {}) {
      view.sideOpen = Boolean(open);
      if (remember) rememberSide();
      // Trash must remain reachable after the last chapter (or whole book)
      // has been moved there. In that state the side panel is the workspace,
      // so rendering only the panel would leave its hidden parent unchanged.
      if (!view.chapter) render();
      else renderSide();
    }

    function setSideTab(tab) {
      if (tab === 'checks') tab = 'insights';
      if (!SIDE_TABS.includes(tab)) return;
      view.sideTab = tab;
      if (!view.sideOpen) view.sideOpen = true;
      rememberSide();
      if (!view.chapter) render();
      else renderSide();
    }

    function toggleSideTab(tab) {
      if (view.sideOpen && view.sideTab === tab) setSideOpen(false);
      else setSideTab(tab);
    }

    function renderSide() {
      const main = el(ids.main);
      const side = el(ids.side);
      if (main) main.classList?.toggle?.('side-open', view.sideOpen);
      if (side) side.classList?.toggle?.('hidden', !view.sideOpen);
      for (const [tab, id] of [
        ['world', ids.sideToggle], ['plan', ids.planToggle],
        ['search', ids.searchToggle], ['style', ids.styleToggle],
      ]) {
        const toggle = el(id);
        if (!toggle) continue;
        const active = view.sideOpen && view.sideTab === tab;
        toggle.setAttribute?.('aria-pressed', active ? 'true' : 'false');
        toggle.classList?.toggle?.('active', active);
      }
      if (!view.sideOpen) return;
      const sideHeading = el(ids.sideHeading);
      if (sideHeading) sideHeading.textContent = ({
        plan: 'Chapter plan', world: 'World reference', search: 'Find in book',
        style: 'Book style', insights: 'Insights', trash: 'Manuscript trash',
      })[view.sideTab] || 'Manuscript';
      const tabs = el(ids.sideTabs);
      if (tabs && typeof tabs.querySelectorAll === 'function') {
        tabs.querySelectorAll('[data-side-tab]').forEach(button => {
          const active = button.dataset.sideTab === view.sideTab;
          button.classList.toggle('active', active);
          button.setAttribute('aria-selected', active ? 'true' : 'false');
        });
      }
      for (const [tab, id] of [
        ['plan', ids.sidePlan], ['world', ids.sideWorld], ['search', ids.sideSearchPanel],
        ['style', ids.sideStyle], ['insights', ids.sideInsights], ['trash', ids.sideTrash],
      ]) {
        const section = el(id);
        if (section) section.classList?.toggle?.('hidden', view.sideTab !== tab);
      }
      renderPlan();
      renderSearch();
      renderTrash();
      renderStyleForm();
      renderChecks();
      if (view.sideTab === 'insights') renderInsights();
      renderWorld();
    }

    // ------------------------------------------------------------------
    // Plan
    // ------------------------------------------------------------------

    function setControlValue(id, value) {
      const control = el(id);
      const next = String(value ?? '');
      if (control && String(control.value ?? '') !== next) control.value = next;
    }

    function renderPlanStatus() {
      const status = el(ids.planSave);
      if (status) status.textContent = view.detailsStatus || '';
    }

    function renderPlan() {
      const chapter = view.chapter;
      for (const id of [ids.planPov, ids.planSetting, ids.planLabels, ids.planSynopsis,
                        ids.planNotes, ids.chapterStatus, ids.target,
                        ids.duplicateChapter]) {
        const control = el(id);
        if (control) control.disabled = !chapter || view.detailsSaving;
      }
      if (!chapter) {
        renderPlanStatus();
        return;
      }
      if (!view.detailsSaving && detailsRevision <= detailsSavedRevision) {
        setControlValue(ids.planPov, chapter.pov || '');
        setControlValue(ids.planSetting, chapter.setting || '');
        setControlValue(ids.planLabels, (chapter.labels || []).join(', '));
        setControlValue(ids.planSynopsis, chapter.synopsis || '');
        setControlValue(ids.planNotes, chapter.notes || '');
      }
      setControlValue(ids.chapterStatus, chapter.status || 'draft');
      setControlValue(ids.target, chapter.target_words || '');
      renderPlanStatus();
      hub.renderScenes?.();
      hub.renderTools?.();
    }

    async function setChapterStatus(status) {
      if (!view.chapter) return null;
      if (!await flush()) return null;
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
      if (!await flush()) return null;
      const result = await runCommand({
        action: 'set_target', book: view.bookId, chapter: view.chapter.chapter,
        target_words: target,
      });
      if (result) view.chapter.target_words = target;
      render();
      return result;
    }

    function chapterDetailsFromForm() {
      return {
        pov: String(el(ids.planPov)?.value || ''),
        setting: String(el(ids.planSetting)?.value || ''),
        labels: String(el(ids.planLabels)?.value || '').split(',').map(row => row.trim()).filter(Boolean),
        synopsis: String(el(ids.planSynopsis)?.value || ''),
        notes: String(el(ids.planNotes)?.value || ''),
      };
    }

    async function saveChapterDetails() {
      if (!view.chapter) return null;
      if (detailsSavePromise) return detailsSavePromise;
      if (detailsTimer) { cancel(detailsTimer); detailsTimer = null; }
      const details = chapterDetailsFromForm();
      const revision = detailsRevision;
      const bookId = view.bookId;
      const chapterId = view.chapter.chapter;
      view.detailsSaving = true;
      view.detailsStatus = 'Saving chapter plan…';
      renderPlan();
      detailsSavePromise = (async () => {
        const result = await runCommand({
          action: 'set_details', book: bookId, chapter: chapterId, details,
        });
        const stillOpen = view.chapter && view.bookId === bookId
          && view.chapter.chapter === chapterId;
        view.detailsSaving = false;
        if (!result) {
          if (stillOpen) {
            view.detailsStatus = 'Plan not saved';
            renderPlan();
          }
          return null;
        }
        detailsSavedRevision = Math.max(detailsSavedRevision, revision);
        if (stillOpen && detailsRevision === revision) {
          Object.assign(view.chapter, details);
          view.detailsStatus = 'Plan saved';
          render();
        } else if (stillOpen) {
          view.detailsStatus = 'Unsaved plan changes';
          renderPlanStatus();
        }
        return result;
      })();
      try {
        return await detailsSavePromise;
      } finally {
        detailsSavePromise = null;
        if (view.chapter && detailsSavedRevision >= revision
            && detailsRevision > detailsSavedRevision && !detailsTimer) {
          detailsTimer = schedule(() => {
            detailsTimer = null;
            saveChapterDetails();
          }, 0);
        }
      }
    }

    async function flushChapterDetails() {
      if (detailsTimer) { cancel(detailsTimer); detailsTimer = null; }
      if (detailsSavePromise) await detailsSavePromise;
      if (!view.chapter || detailsRevision <= detailsSavedRevision) return null;
      return saveChapterDetails();
    }

    /* Plan edits that have not reached the server; navigation waits on them. */
    function detailsPending() {
      return detailsRevision > detailsSavedRevision;
    }

    /* Forget any pending plan edit: the chapter is closing. */
    function cancelDetails() {
      if (detailsTimer) { cancel(detailsTimer); detailsTimer = null; }
      detailsRevision = 0;
      detailsSavedRevision = 0;
    }

    function scheduleDetailsSave() {
      if (!view.chapter) return;
      detailsRevision += 1;
      view.detailsStatus = 'Unsaved plan changes';
      renderPlanStatus();
      if (detailsTimer) cancel(detailsTimer);
      detailsTimer = schedule(() => {
        detailsTimer = null;
        saveChapterDetails();
      }, 700);
    }

    // ------------------------------------------------------------------
    // Find in book
    // ------------------------------------------------------------------

    function renderSearch() {
      setControlValue(ids.bookSearch, view.bookSearch);
      const summary = el(ids.searchSummary);
      const list = el(ids.searchResults);
      const result = view.searchResults;
      if (summary) {
        summary.textContent = view.searchBusy ? 'Searching…'
          : result?.error ? `Search failed · ${result.error}`
            : result ? `${result.matches || 0} match${result.matches === 1 ? '' : 'es'} in ${(result.chapters || []).length} chapter${(result.chapters || []).length === 1 ? '' : 's'}`
              : '';
      }
      if (!list) return;
      list.innerHTML = (result?.chapters || []).map(row =>
        `<li><button type="button" class="manuscript-search-result" data-search-chapter="${escapeHtml(row.file)}"><strong>${escapeHtml(row.title)} · ${row.matches}</strong><span>${escapeHtml(row.excerpt)}</span></button></li>`).join('');
    }

    async function searchBook(query) {
      const book = currentBook();
      const needle = String(query ?? view.bookSearch).trim();
      view.bookSearch = String(query ?? view.bookSearch);
      if (!book || !needle) {
        view.searchResults = null;
        view.searchBusy = false;
        renderSearch();
        return null;
      }
      view.searchBusy = true;
      renderSearch();
      let result;
      try {
        result = await api(manuscriptUrl(view.worldId, '/search', { book: book.id, q: needle }));
      } catch (error) {
        result = { ok: false, body: { error: error.message } };
      }
      view.searchBusy = false;
      if (!result.ok) {
        view.searchResults = { query: needle, matches: 0, chapters: [], error: result.body?.error || 'Search failed' };
      } else {
        view.searchResults = result.body;
      }
      renderSearch();
      return view.searchResults;
    }

    function scheduleBookSearch(query) {
      view.bookSearch = String(query || '');
      if (searchTimer) cancel(searchTimer);
      if (!view.bookSearch.trim()) {
        view.searchResults = null;
        renderSearch();
        return;
      }
      searchTimer = schedule(() => {
        searchTimer = null;
        searchBook();
      }, 250);
    }

    function replaceAllInChapter() {
      if (!view.chapter) return 0;
      const find = String(el(ids.replaceFind)?.value || '');
      const replacement = String(el(ids.replaceWith)?.value || '');
      const changed = replaceAllLiteral(view.text, find, replacement);
      if (!changed.count) {
        announceInteraction('unavailable', 'No text replaced', find ? `“${find}” is not in this chapter.` : 'Enter text to find.');
        return 0;
      }
      replaceText(changed.text);
      announceInteraction('completed', `${changed.count} replacement${changed.count === 1 ? '' : 's'} ready`,
        'Review the chapter; CartoVox will save the change and keep the previous text in history.');
      return changed.count;
    }

    // ------------------------------------------------------------------
    // Book style and editor zoom
    // ------------------------------------------------------------------

    function applyStyle() {
      const main = el(ids.main);
      if (!main || !main.style) return;
      const css = styleToCss(currentStyle());
      // A reading face chosen on this computer changes the writing view
      // only; the book's pages, Read view and exports keep the book's font.
      main.style.setProperty('--ms-font', Text.screenFontStack(view.screenFont, currentStyle()));
      main.style.setProperty('--ms-heading-font', css.headingFont);
      main.style.setProperty('--ms-size', css.size);
      main.style.setProperty('--ms-editor-size',
        `${(Number.parseFloat(css.size) * view.zoom / 100).toFixed(2)}px`);
      main.style.setProperty('--ms-line', css.lineHeight);
      main.style.setProperty('--ms-measure', css.measure);
      /* Zoom is a view scale, not a font-size stepper: the column grows with
         the letters, so the words on a line stay the words on a line and a
         wide screen is actually used. A book set to full width has no
         measure to scale. */
      main.style.setProperty('--ms-editor-measure', css.measure === 'none'
        ? 'none'
        : `${Math.round(Number.parseFloat(css.measure) * view.zoom / 100)}px`);
      main.style.setProperty('--ms-align', currentStyle().text_align);
      main.style.setProperty('--ms-heading-align', currentStyle().heading_align);
      main.classList?.toggle?.('ms-indent', css.indent);
      main.classList?.toggle?.('ms-gap', css.gap);
    }

    async function setBookStyle(updates) {
      const book = currentBook();
      if (!book) return null;
      const result = await runCommand({ action: 'set_style', book: book.id, style: updates });
      applyStyle();
      renderStyleForm();
      if (view.reading) await buildReadView();
      if (result && view.manuscript?.showcase?.book === book.id) {
        document.dispatchEvent?.(new CustomEvent('atlas:manuscript-cover-changed'));
      }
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
      const preview = el('manuscript-cover-preview');
      if (preview) preview.innerHTML = Design.coverHtml(view.worldId, currentBook() || {}, style);
      const showcase = el('manuscript-showcase');
      if (showcase) showcase.value = view.manuscript?.showcase?.book === view.bookId ? view.manuscript.showcase.kind : 'none';
      const sizeValue = el(ids.styleSizeValue);
      if (sizeValue) sizeValue.textContent = `${style.font_size}px`;
      const zoomValue = el(ids.zoomValue);
      if (zoomValue) zoomValue.textContent = `${view.zoom}%`;
      const screenFont = el(ids.screenFont);
      if (screenFont && screenFont.value !== (view.screenFont || '')) screenFont.value = view.screenFont || '';
      const zoomIndex = ZOOM_LEVELS.indexOf(view.zoom);
      const zoomOut = el(ids.zoomOut);
      const zoomIn = el(ids.zoomIn);
      if (zoomOut) zoomOut.disabled = zoomIndex <= 0;
      if (zoomIn) zoomIn.disabled = zoomIndex >= ZOOM_LEVELS.length - 1;
    }

    function setEditorZoom(value) {
      const requested = Number(value);
      view.zoom = ZOOM_LEVELS.reduce((closest, level) =>
        Math.abs(level - requested) < Math.abs(closest - requested) ? level : closest, 100);
      rememberZoom(view.zoom);
      applyStyle();
      renderStyleForm();
      return view.zoom;
    }

    function stepEditorZoom(direction) {
      const current = Math.max(0, ZOOM_LEVELS.indexOf(view.zoom));
      const next = Math.max(0, Math.min(ZOOM_LEVELS.length - 1,
        current + (direction < 0 ? -1 : 1)));
      return setEditorZoom(ZOOM_LEVELS[next]);
    }

    // ------------------------------------------------------------------
    // Checks
    // ------------------------------------------------------------------

    async function runChecks() {
      const book = currentBook();
      if (!book || view.checksBusy) return null;
      if (!await flush()) return null;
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
          ? 'Checks wiki links, names against the world’s spelling, journey times against the map and scenes against the world, with chapter word-target progress.'
          : 'Open a book to check it.'}</p>`;
        return;
      }
      const totals = report.totals || {};
      const parts = [];
      parts.push(`<p class="manuscript-checks-summary">${totals.unresolved_links || 0} unresolved reference${totals.unresolved_links === 1 ? '' : 's'} · `
        + `${totals.below_target || 0} chapter${totals.below_target === 1 ? '' : 's'} below target · `
        + `${totals.scene_issues || 0} scene${totals.scene_issues === 1 ? '' : 's'} at odds with the world</p>`);
      for (const chapter of report.chapters || []) {
        const issues = (chapter.unresolved_links?.length || 0) + (chapter.scene_issues?.length || 0);
        parts.push(`<section class="manuscript-checks-chapter">
          <h4><button type="button" class="manuscript-checks-open" data-open-chapter="${escapeHtml(chapter.file)}">${escapeHtml(chapter.title)}</button>
            <span>${issues ? `${issues} to look at` : 'clear'}</span></h4>`);
        if (chapter.below_target) {
          parts.push(`<p class="manuscript-checks-item">${formatWords(chapter.words)} of a ${Number(chapter.target_words).toLocaleString()}-word target.</p>`);
        }
        for (const link of chapter.unresolved_links || []) {
          const meant = (link.suggestions || []).map(title => `<span class="manuscript-wikilink">${escapeHtml(title)}</span>`);
          parts.push(`<p class="manuscript-checks-item"><span class="manuscript-wikilink">${escapeHtml(link.target)}</span> ${link.kind === 'figure' ? 'is not an available map or plan of this world.' : 'has no page in the vault.'}${meant.length ? ` Did you mean ${meant.join(' or ')}?` : ''}</p>`);
        }
        for (const issue of chapter.scene_issues || []) {
          // The label opens the scene itself, not just its chapter.
          const label = Number.isInteger(issue.scene_index)
            ? `<button type="button" class="manuscript-checks-open" data-open-chapter="${escapeHtml(chapter.file)}" data-scene-jump="${issue.scene_index}" title="Open this scene">${escapeHtml(issue.label)}</button>`
            : `<strong>${escapeHtml(issue.label)}</strong>`;
          parts.push(`<p class="manuscript-checks-item ms-check-${escapeHtml(issue.kind)}">${label} ${escapeHtml(issue.message)}</p>`);
        }
        parts.push('</section>');
      }
      body.innerHTML = parts.join('');
    }

    // ------------------------------------------------------------------
    // Wiring
    // ------------------------------------------------------------------

    function bind() {
      listen(el(ids.chapterStatus), 'change', event => {
        setChapterStatus(event?.target?.value);
      });
      listen(el(ids.target), 'change', event => {
        setChapterTarget(event?.target?.value);
      });
      for (const id of [ids.planPov, ids.planSetting, ids.planLabels, ids.planSynopsis, ids.planNotes]) {
        listen(el(id), 'input', () => { scheduleDetailsSave(); });
      }
      listen(el('manuscript-edit-cover'), 'click', async () => {
        await setReading(false); setSideTab('style');
        el('manuscript-cover-settings')?.scrollIntoView?.({ block: 'start' });
      });
      listen(el('manuscript-showcase'), 'change', async event => {
        const result = await runCommand({ action: 'set_showcase', book: view.bookId, kind: event.target.value });
        renderStyleForm();
        if (result) document.dispatchEvent?.(new CustomEvent('atlas:manuscript-cover-changed'));
      });
      listen(el(ids.planToggle), 'click', () => { toggleSideTab('plan'); });
      listen(el(ids.sideToggle), 'click', () => { toggleSideTab('world'); });
      listen(el(ids.searchToggle), 'click', () => { toggleSideTab('search'); });
      listen(el(ids.styleToggle), 'click', () => { toggleSideTab('style'); });
      listen(el(ids.trashOpen), 'click', () => { setSideTab('trash'); });
      listen(el(ids.sideClose), 'click', () => { setSideOpen(false); });
      listen(el(ids.zoomOut), 'click', () => { stepEditorZoom(-1); });
      listen(el(ids.zoomIn), 'click', () => { stepEditorZoom(1); });
      listen(el(ids.zoomReset), 'click', () => { setEditorZoom(100); });
      listen(el(ids.screenFont), 'change', event => {
        const value = String(event?.target?.value || '');
        view.screenFont = Text.SCREEN_FONTS.includes(value) ? value : '';
        rememberScreenFont(view.screenFont);
        applyStyle();
      });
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
      listen(el(ids.checksBody), 'click', async event => {
        const button = event?.target?.closest?.('[data-open-chapter]');
        if (!button || !view.bookId) return;
        const file = button.dataset.openChapter;
        if (button.dataset.sceneJump === undefined) {
          openChapter(view.bookId, file);
          return;
        }
        if (view.chapter?.chapter !== file && !await openChapter(view.bookId, file)) return;
        hub.jumpToScene?.(Number(button.dataset.sceneJump));
      });
      listen(el(ids.bookSearch), 'input', event => {
        scheduleBookSearch(event?.target?.value);
      });
      listen(el(ids.searchResults), 'click', event => {
        const button = event?.target?.closest?.('[data-search-chapter]');
        if (!button || !view.bookId) return;
        openChapter(view.bookId, button.dataset.searchChapter);
      });
    }

    function dispose() {
      if (detailsTimer) { cancel(detailsTimer); detailsTimer = null; }
      if (searchTimer) { cancel(searchTimer); searchTimer = null; }
    }

    const panels = {
      setSideOpen, setSideTab, toggleSideTab, renderSide,
      renderPlan, renderPlanStatus, setChapterStatus, setChapterTarget,
      saveChapterDetails, flushChapterDetails, detailsPending, cancelDetails, scheduleDetailsSave,
      renderSearch, searchBook, scheduleBookSearch, replaceAllInChapter,
      applyStyle, setBookStyle, renderStyleForm, setEditorZoom, stepEditorZoom,
      runChecks, renderChecks,
      bindPanels: bind, disposePanels: dispose,
    };
    Object.assign(hub, panels);
    return panels;
  }

  return Object.freeze({ create });
}));
