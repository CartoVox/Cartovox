/* Manuscript side panels: Plan, Find, Style, Checks and Trash.

   The panel shell (open/closed, which tab, the toolbar toggles) and every
   tab except World, which manuscript-world.js draws. Plan edits save on
   their own debounce and are flushed before any navigation; Style writes
   the book style and the local editor zoom; Checks runs the continuity
   report and acts on its findings (show a route, add travel days, accept);
   Find searches the book and replaces within the open chapter. */
(function attachAtlasManuscriptPanels(root, factory) {
  const text = typeof module === 'object' && module.exports ? require('./manuscript-text.js') : root.AtlasManuscriptText;
  const design = typeof module === 'object' && module.exports ? require('./manuscript-design.js') : root.AtlasManuscriptDesign;
  const api = factory(text, design);
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasManuscriptPanels = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function manuscriptPanelsModule(Text, Design) {
  'use strict';
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps the device's own, as toLocaleString() wrote it.
  const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);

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
    let searchRevision = 0;
    let previousStyle = null;
    let checksTimer = null;
    let checksFreshnessBusy = false;
    let checksRevision = 0;

    // ------------------------------------------------------------------
    // Panel shell
    // ------------------------------------------------------------------

    function setSideOpen(open, { remember = true } = {}) {
      const returnCaret = !open && view.sideOpen && view.sideTab === 'style' && view.chapter;
      view.sideOpen = Boolean(open);
      if (remember) rememberSide();
      // Trash must remain reachable after the last chapter (or whole book)
      // has been moved there. In that state the side panel is the workspace,
      // so rendering only the panel would leave its hidden parent unchanged.
      if (!view.chapter) render();
      else renderSide();
      if (returnCaret) ctx.editor.surface?.focus?.();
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

    function renderSide() {
      const main = el(ids.main);
      const side = el(ids.side);
      if (main) main.classList?.toggle?.('side-open', view.sideOpen);
      if (side) side.classList?.toggle?.('hidden', !view.sideOpen);
      if (!view.sideOpen) return;
      const sideHeading = el(ids.sideHeading);
      if (sideHeading) sideHeading.textContent = ({
        plan: t('Chapter plan'), world: t('World reference'), search: t('Find'),
        style: t('Book style'), insights: t('Insights'), trash: t('Manuscript trash'), draft: t('Drafting desk'),
      })[view.sideTab] || t('Manuscript');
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
        ['style', ids.sideStyle], ['insights', ids.sideInsights], ['trash', ids.sideTrash], ['draft', ids.sideDraft],
      ]) {
        const section = el(id);
        if (section) section.classList?.toggle?.('hidden', view.sideTab !== tab);
      }
      renderPlan();
      if (view.sideTab === 'search' && view.bookSearch && el('manuscript-find-scope')?.value === 'chapter')
        searchBook();
      else renderSearch();
      renderTrash();
      renderStyleForm();
      renderChecks();
      if (view.sideTab === 'insights') renderInsights();
      renderWorld();
      if (view.sideTab === 'draft') hub.renderDrafting?.();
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
      for (const id of [ids.planPov, ids.planSetting, ids.planLabels, ids.planPart, ids.planSynopsis,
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
        setControlValue(ids.planPart, chapter.part || '');
        setControlValue(ids.planSynopsis, chapter.synopsis || '');
        setControlValue(ids.planNotes, chapter.notes || '');
      }
      setControlValue(ids.chapterStatus, chapter.status || 'draft');
      setControlValue(ids.target, chapter.target_words || '');
      renderPlanArt();
      renderPlanStatus();
      hub.renderScenes?.();
      hub.renderTools?.();
    }

    /* The chapter's heading picture and its Part's: a picture on the
       research shelf or one of the world's maps, plates and arms. Each is
       saved on its own when chosen, never with the rest of the plan, so a
       list still loading cannot clear a choice. */
    function artOptions(selected) {
      const book = hub.currentBook?.();
      const shelf = (book?.research || []).filter(row => row.kind === 'image');
      const figures = view.figures || [];
      const known = !selected || shelf.some(row => `research/${row.file}` === selected) || figures.some(row => row.path === selected);
      return `<option value="">${escapeHtml(t('No picture'))}</option>`
        + (shelf.length ? `<optgroup label="${escapeHtml(t('Research shelf'))}">${shelf.map(row => `<option value="research/${escapeHtml(row.file)}"${selected === `research/${row.file}` ? ' selected' : ''}>${escapeHtml(row.title)}</option>`).join('')}</optgroup>` : '')
        + (figures.length ? `<optgroup label="${escapeHtml(t('Maps and plates'))}">${figures.map(row => `<option value="${escapeHtml(row.path)}"${selected === row.path ? ' selected' : ''}>${escapeHtml(row.label)}</option>`).join('')}</optgroup>` : '')
        + (known ? '' : `<option value="${escapeHtml(selected)}" selected>${escapeHtml(selected)}</option>`);
    }

    function renderPlanArt() {
      const chapter = view.chapter;
      for (const [id, key] of [['manuscript-plan-heading-art', 'heading_image'], ['manuscript-plan-part-art', 'part_image']]) {
        const select = el(id);
        if (!select) continue;
        if (document?.activeElement !== select) select.innerHTML = artOptions(chapter?.[key] || '');
        select.disabled = !chapter || (key === 'part_image' && !String(chapter.part || '').trim());
      }
      const upload = el('manuscript-plan-art-file');
      if (upload) upload.disabled = !chapter;
      if (chapter && !view.figures) hub.loadFigures?.().then(() => { if (view.chapter === chapter) renderPlanArt(); });
    }

    async function setChapterArt(key, value) {
      const chapter = view.chapter;
      if (!chapter || !['heading_image', 'part_image'].includes(key)) return null;
      const result = await runCommand({ action: 'set_details', book: view.bookId, chapter: chapter.chapter,
        details: { [key]: String(value || '') } });
      if (result && view.chapter === chapter) chapter[key] = String(value || '');
      renderPlanArt();
      if (view.reading) hub.buildReadView?.();
      return result;
    }

    async function uploadChapterArt(file) {
      const row = await hub.addResearchPicture?.(file);
      if (!row) return null;
      return setChapterArt('heading_image', `research/${row.file}`);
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
        part: String(el(ids.planPart)?.value || '').trim(),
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
        const matches = result?.matches || 0;
        const chapters = (result?.chapters || []).length;
        summary.textContent = view.searchBusy ? t('Searching…')
          : result?.error ? t('Search failed · {error}', { error: result.error })
            : result ? (result.matches === 1
              ? (chapters === 1 ? t('1 match in 1 chapter') : t('1 match in {chapters} chapters', { chapters }))
              : (chapters === 1 ? t('{count} matches in 1 chapter', { count: matches })
                : t('{count} matches in {chapters} chapters', { count: matches, chapters })))
              : '';
      }
      if (!list) return;
      list.innerHTML = (result?.chapters || []).map(row =>
        `<li><button type="button" class="manuscript-search-result" data-search-book="${escapeHtml(row.book || view.bookId)}" data-search-chapter="${escapeHtml(row.file)}"><strong>${escapeHtml(row.title)} · ${row.matches}</strong><span>${escapeHtml(row.excerpt)}</span></button></li>`).join('');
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
      view.searchResults = null;
      renderSearch();
      const revision = ++searchRevision;
      const world = view.worldId;
      const scope = el('manuscript-find-scope')?.value || 'book';
      const current = () => {
        if (revision !== searchRevision) return false;
        if (world === view.worldId && book.id === view.bookId) return true;
        // Another book or world is open: nothing is being searched in it.
        view.searchBusy = false;
        renderSearch();
        return false;
      };
      try {
        const chapters = [];
        let truncated = false;
        if (scope === 'chapter') {
          // Read the active pane directly, including the last unsaved word.
          const pattern = hub.findPattern(needle);
          const text = String(view.text || '');
          const matches = pattern && text.match(pattern);
          if (matches?.length && view.chapter) {
            const start = Math.max(0, text.search(pattern) - 48);
            chapters.push({ file: view.chapter.chapter, title: view.chapter.title,
              matches: matches.length, excerpt: text.slice(start, start + 160) });
          }
        } else {
          const books = scope === 'series' ? view.manuscript.books : [book];
          const flags = {case: ids.findCase, whole: ids.findWhole, regex: ids.findRegex};
          const options = {};
          for (const [key, id] of Object.entries(flags)) if (el(id)?.checked) options[key] = '1';
          // Bound the request count in flight, and abandon superseded searches.
          for (const row of books) {
            if (!current()) return null;
            const result = await api(manuscriptUrl(world, '/search', { book: row.id, q: needle, ...options }));
            if (!result.ok) throw new Error(result.body?.error || t('Search failed'));
            truncated ||= result.body.truncated;
            for (const hit of result.body.chapters || []) {
              chapters.push({...hit, book: row.id, title: scope === 'series'
                ? [row.title || row.id, hit.title].join(' · ') : hit.title});
            }
          }
        }
        if (!current()) return null;
        view.searchResults = {query: needle, chapters, truncated,
          matches: chapters.reduce((count, row) => count + row.matches, 0)};
      } catch (error) {
        if (!current()) return null;
        view.searchResults = {query: needle, matches: 0, chapters: [], error: error.message};
      }
      view.searchBusy = false;
      renderSearch();
      return view.searchResults;
    }

    function scheduleBookSearch(query) {
      ++searchRevision;
      view.searchBusy = false;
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
        announceInteraction('unavailable', t('No text replaced'), find ? t('“{text}” is not in this chapter.', { text: find }) : t('Enter text to find.'));
        return 0;
      }
      replaceText(changed.text);
      announceInteraction('completed', counted(changed.count, '1 replacement ready', '{count} replacements ready'),
        t('The previous text stays in Versions.'));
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
      renderSample(currentStyle());
    }

    function renderSample(style) {
      const sample = el('manuscript-style-example');
      const undo = el('manuscript-style-undo');
      if (undo) undo.disabled = !previousStyle || previousStyle.book !== view.bookId
        || previousStyle.world !== view.worldId;
      const heading = sample?.querySelector?.('h3');
      if (!heading) return;
      const css = styleToCss(style);
      Object.assign(sample.style, {fontFamily: css.font, fontSize: css.size, lineHeight: css.lineHeight,
        textAlign: style.text_align});
      heading.textContent = view.chapter?.title || currentBook()?.title || t('Chapter');
      Object.assign(heading.style, {fontFamily:css.headingFont, textAlign:style.heading_align});
      const para = sample.querySelector('p');
      sample.style.maxWidth = css.measure;
      para.style.marginBlockStart = css.gap ? '1em' : '0';
      para.style.textIndent = css.indent ? '1em' : '';
      para.textContent = String(view.text || '').trim().slice(0, 190)
        || t('The ferry had stopped running the year the river moved.');
    }

    async function setBookStyle(updates, undo = false) {
      const book = currentBook();
      if (!book) return null;
      const style = currentStyle();
      const before = Object.fromEntries(Object.keys(updates).map(key => [key, style[key]]));
      const world = view.worldId;
      const result = await runCommand({ action: 'set_style', book: book.id, style: updates });
      if (world !== view.worldId || book.id !== view.bookId) return result;
      if (result) previousStyle = undo ? null : {world, book: book.id, before};
      applyStyle();
      renderStyleForm();
      // A book layout can change the source surface and live Brew preview.
      // Refresh now, even when there is no pending prose autosave.
      hub.render();
      if (view.reading) await buildReadView();
      if (result && view.manuscript?.showcase?.book === book.id) {
        document.dispatchEvent?.(new CustomEvent('atlas:manuscript-cover-changed'));
      }
      return result;
    }

    /* Style › Also by: add the world's other books by this author to the
       page, each series in reading order, after what is already written
       there; a title already on the page is not added twice. */
    async function fillAlsoBy() {
      const book = currentBook();
      const box = el(ids.alsoBy);
      if (!book || !box) return null;
      const written = String(box.value || '').replace(/\s+$/, '');
      const have = new Set(written.split('\n').map(line => line.trim().toLowerCase()).filter(Boolean));
      const titles = Text.alsoByTitles(view.manuscript?.books || [], book)
        .filter(title => !have.has(title.toLowerCase()));
      if (!titles.length) {
        announceInteraction('unavailable', t('No other books to list'),
          t('This world has no other books by this author that the page does not already list.'));
        return null;
      }
      box.value = [written, ...titles].filter(Boolean).join('\n');
      return setBookStyle({ also_by: box.value });
    }

    /* Style › Book map: the world drawn in black ink at the book's trim
       (world/book_map.py), placed in the open chapter as a figure or
       downloaded for the printer. */
    const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

    async function bookMap(kind, button) {
      const book = currentBook();
      if (!view.worldId || !book) return;
      const status = el('book-map-status');
      const value = id => el(id)?.value;
      const choices = {
        trim: value('book-map-trim'), page: value('book-map-page'), dpi: value('book-map-dpi'),
        ink: value('book-map-ink'), focus: value('book-map-focus'),
        labels: el('book-map-labels')?.checked !== false, title: book.title || '',
        borders: el('book-map-borders')?.checked !== false, roads: el('book-map-roads')?.checked === true,
      };
      const lang = globalThis.__atlasInterfaceLanguage?.language?.() || 'en';
      const query = Design.bookMapQuery(choices, currentStyle(),
        kind === 'insert' ? { save: '1', lang } : { format: kind, lang });
      if (button) button.disabled = true;
      if (status) status.textContent = t('Drawing the book map…');
      try {
        const response = await fetch(`/api/worlds/${encodeURIComponent(view.worldId)}/book-map?${query}`);
        if (!response.ok) {
          const body = await response.json().catch(() => ({}));
          throw new Error(body.error || t('The book map could not be drawn'));
        }
        if (kind === 'insert') {
          const body = await response.json();
          hub.insertFigure?.(body.path, body.caption);
          if (status) status.textContent = t('Placed in the chapter and saved under {path}.', { path: body.path });
        } else {
          const name = `${book.title || 'Book'} map.${kind === 'tiff' ? 'tif' : kind}`;
          globalThis.AtlasHelpers.saveBlob(await response.blob(), globalThis.AtlasHelpers.safeFilename(name), { document });
          if (status) status.textContent = t('Book map downloaded.');
        }
      } catch (error) {
        if (status) status.textContent = error.message;
      } finally {
        if (button) button.disabled = false;
      }
    }

    /* The Ground choice gains the world's named continents, once per world
       (GET …/book-map?continents=1), after its two fixed choices. */
    let bookMapContinentsFor = '';
    async function fillBookMapContinents() {
      const select = el('book-map-focus');
      const worldId = view.worldId;
      if (!select || !worldId || bookMapContinentsFor === worldId) return;
      bookMapContinentsFor = worldId;
      select.querySelectorAll('option[data-continent]').forEach(option => option.remove());
      try {
        const response = await fetch(`/api/worlds/${encodeURIComponent(worldId)}/book-map?continents=1`);
        const body = response.ok ? await response.json() : {};
        if (view.worldId !== worldId) return;
        for (const row of body.continents || []) {
          const option = document.createElement('option');
          option.value = row.id;
          option.dataset.continent = '';
          option.textContent = row.name;
          select.append(option);
        }
      } catch (_error) {
        bookMapContinentsFor = '';
      }
    }

    /* The world's campaigns, any of which a book's scenes may take their
       weather from; a campaign since deleted stays listed while chosen. */
    function fillCampaigns() {
      const select = el('manuscript-style-campaign');
      if (!select || typeof select.querySelectorAll !== 'function') return;
      const chosen = String(currentStyle().campaign || '');
      const rows = [...(view.manuscript?.campaigns || [])];
      if (chosen && !rows.some(row => row.id === chosen)) rows.push({id: chosen, name: chosen});
      const key = JSON.stringify(rows);
      if (select.dataset.filled === key) return;
      select.dataset.filled = key;
      select.querySelectorAll('option[data-campaign]').forEach(option => option.remove());
      for (const row of rows) {
        const option = document.createElement('option');
        option.value = row.id;
        option.dataset.campaign = '';
        option.textContent = row.name;
        select.append(option);
      }
    }

    /* Style › E-book cover: the cover design's own picture, a picture on
       the research shelf (finished art, used as drawn) or a map or plate. */
    function fillEbookCover() {
      const select = el('manuscript-ebook-cover');
      if (!select || document?.activeElement === select) return;
      const chosen = currentStyle().ebook_cover || '';
      const options = artOptions(chosen).replace(`<option value="">${escapeHtml(t('No picture'))}</option>`,
        `<option value="">${escapeHtml(t('The cover design above'))}</option>`);
      if (select.dataset.filled !== options) {
        select.innerHTML = options;
        select.dataset.filled = options;
      }
      if (currentBook() && !view.figures) hub.loadFigures?.().then(() => { if (view.figures) fillEbookCover(); });
    }

    async function uploadEbookCover(file) {
      const row = await hub.addResearchPicture?.(file);
      if (!row) return null;
      return setBookStyle({ ebook_cover: `research/${row.file}` });
    }

    function renderStyleForm() {
      const section = el(ids.sideStyle);
      if (!section || typeof section.querySelectorAll !== 'function') return;
      void fillBookMapContinents();
      fillCampaigns();
      fillEbookCover();
      const style = currentStyle();
      const book = currentBook();
      section.querySelectorAll('[data-style-key]').forEach(control => {
        const key = control.dataset.styleKey;
        if ((key === 'font' || key === 'heading_font') && control.tagName === 'SELECT') {
          globalThis.AtlasAuthorFonts?.populateSelect?.(control);
        }
        control.disabled = !book;
        if (control.type === 'checkbox') control.checked = Boolean(style[key]);
        // A matter page being typed keeps its words until it is left.
        else if (control.ownerDocument?.activeElement === control && control.tagName === 'TEXTAREA') return;
        else if (String(control.value) !== String(style[key] ?? '')) control.value = style[key] ?? '';
      });
      const fill = el(ids.alsoByFill);
      if (fill) fill.disabled = !book;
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

    /* Every finding has one shape (world/manuscript/continuity_checks.py):
       kind and kind_label, the scene and its label, the words quoted and the
       sentence they sit in, what the world says, high or low confidence, and
       the actions the panel offers. Low-confidence findings stay folded
       until asked for; settled (by the Continuity Log) and accepted ones are
       listed at the end so nothing leaves the list silently. */

    async function runChecks({ quiet = false } = {}) {
      const book = currentBook();
      if (!book || view.checksBusy) return null;
      if (!await flush()) return null;
      const worldId = view.worldId;
      const revision = checksRevision;
      view.checksBusy = true;
      if (!quiet) renderChecks();
      let result;
      try {
        result = await api(manuscriptUrl(worldId, '/continuity', { book: book.id }));
      } catch (error) {
        result = { ok: false, status: 0, body: { error: error.message } };
      }
      view.checksBusy = false;
      if (view.worldId !== worldId || currentBook()?.id !== book.id) return null;
      if (!result.ok) {
        announceInteraction('failed', t('Checks did not run'), result.body?.error || t('The report could not be built.'));
        renderChecks();
        return null;
      }
      view.checks = result.body;
      if (revision !== checksRevision) invalidateChecks('The book changed while these checks ran.');
      renderChecks();
      return view.checks;
    }

    async function openReview(target) {
      view.checksShowLow = true;
      setSideTab('checks');
      const report = await runChecks();
      if (!report) throw new Error(t('Continuity could not be checked. Use Run checks in Manuscript to retry.'));
      const body = el(ids.checksBody);
      const reference = target.reference && [...(body?.querySelectorAll('[data-review-reference]') || [])].find(row => row.dataset.reviewReference === target.reference && row.dataset.reviewChapter === target.chapter);
      const match = reference || (target.finding
        ? [...(body?.querySelectorAll('[data-finding]') || [])].find(row => row.dataset.finding === target.finding)
        : [...(body?.querySelectorAll('[data-open-chapter]') || [])].find(row => row.dataset.openChapter === target.chapter));
      const focus = match || body;
      if (focus) { focus.tabIndex = -1; focus.scrollIntoView({block: 'nearest'}); focus.focus(); }
    }

    function invalidateChecks(reason = 'The book changed since these checks ran.') {
      checksRevision += 1;
      if (view.checks) {
        view.checks.fresh = false;
        view.checks.stale_reason = reason;
      }
      renderChecks();
    }

    async function checkFreshness() {
      checksTimer = null;
      const report = view.checks;
      if (!report?.input_fingerprint || report.fresh === false || checksFreshnessBusy
          || view.checksBusy || !view.sideOpen || view.sideTab !== 'insights') return;
      checksFreshnessBusy = true;
      try {
        const result = await api(manuscriptUrl(view.worldId, '/continuity', {
          book: report.book, fingerprint: report.input_fingerprint,
        }));
        if (view.checks !== report) return;
        if (!result.ok || result.body?.fresh !== true) {
          invalidateChecks(result.ok ? 'The saved book or world changed since these checks ran.'
            : 'The saved inputs could not be verified. Run checks again.');
        }
      } catch (_error) {
        if (view.checks === report) invalidateChecks('The saved inputs could not be verified. Run checks again.');
      } finally {
        checksFreshnessBusy = false;
        renderChecks();
      }
    }

    function scheduleFreshness() {
      if (checksTimer || checksFreshnessBusy || view.checksBusy || !view.sideOpen
          || view.sideTab !== 'insights' || view.checks?.fresh === false
          || !view.checks?.input_fingerprint) return;
      checksTimer = schedule(checkFreshness, 5000);
    }

    // A count in a whole message, the one and the many each its own, so
    // every language words the number its way.
    function counted(count, one, many) {
      return Number(count) === 1 ? t(one) : t(many, { count: deviceNumber(Number(count)) });
    }

    function findingById(id) {
      for (const chapter of view.checks?.chapters || []) {
        for (const key of ['scene_issues', 'accepted', 'settled']) {
          const issue = (chapter[key] || []).find(row => row.id === id);
          if (issue) return { chapter, issue, key };
        }
      }
      return null;
    }

    function excerptHtml(issue) {
      const sentence = String(issue.excerpt || '');
      if (!sentence) return '';
      const quote = String(issue.quote || '');
      const at = quote ? sentence.toLowerCase().indexOf(quote.toLowerCase()) : -1;
      const body = at < 0 ? escapeHtml(sentence)
        : `${escapeHtml(sentence.slice(0, at))}<strong>${escapeHtml(sentence.slice(at, at + quote.length))}</strong>${escapeHtml(sentence.slice(at + quote.length))}`;
      return `<p class="ms-check-excerpt">${body}</p>`;
    }

    function actionButtons(issue) {
      const buttons = [];
      if (issue.kind === 'renamed' && typeof deps.openContinuityReview === 'function') {
        buttons.push(`<button type="button" class="ms-check-action" data-check-renames title="${escapeHtml(t('Every renamed place in every chapter of every book, to change in one step'))}">${escapeHtml(t('Review across all chapters'))}</button>`);
      }
      for (const action of issue.actions || []) {
        if (view.checks?.fresh === false && ['add_days', 'accept'].includes(action.kind)) continue;
        if (action.kind === 'route' && typeof deps.showRoute === 'function') {
          buttons.push(`<button type="button" class="ms-check-action" data-check-route="${escapeHtml(issue.id)}" title="${escapeHtml(t('Open Travel with the journey from {from} to {to}', { from: action.from_name || '', to: action.to_name || '' }))}" data-i18n="Show the route">Show the route</button>`);
        } else if (action.kind === 'add_days') {
          buttons.push(`<button type="button" class="ms-check-action" data-check-days="${escapeHtml(issue.id)}" title="${escapeHtml(counted(action.days, 'Move this scene 1 day later so the journey fits', 'Move this scene {count} days later so the journey fits'))}">${escapeHtml(counted(action.days, 'Add 1 travel day', 'Add {count} travel days'))}</button>`);
        } else if (action.kind === 'accept') {
          buttons.push(`<button type="button" class="ms-check-action" data-check-accept="${escapeHtml(issue.id)}" title="This is how the book means it: keep it out of Checks" data-i18n="Accept" data-i18n-attrs="title">Accept</button>`);
        }
      }
      return buttons.length ? `<p class="ms-check-actions">${buttons.join('')}</p>` : '';
    }

    /* The renamed places in every chapter of every book, or the embedded
       maps older than the world, in one review; the chapter on screen is
       saved first. */
    async function openContinuityReview(page) {
      if (typeof deps.openContinuityReview !== 'function' || !await flush()) return false;
      try { return await deps.openContinuityReview(page); }
      catch (error) { announceInteraction('unavailable', t('The review could not open'), error.message); return false; }
    }

    function sceneLabel(chapter, issue) {
      // The label opens the scene itself, not just its chapter.
      return Number.isInteger(issue.scene_index)
        ? `<button type="button" class="manuscript-checks-open" data-open-chapter="${escapeHtml(chapter.file)}" data-scene-jump="${issue.scene_index}" title="Open this scene" data-i18n-attrs="title">${escapeHtml(issue.label)}</button>`
        : `<strong>${escapeHtml(issue.label)}</strong>`;
    }

    function findingHtml(chapter, issue) {
      const low = issue.confidence === 'low';
      return `<div class="manuscript-checks-item ms-check-${escapeHtml(issue.kind)}${low ? ' ms-check-low' : ''}" data-finding="${escapeHtml(issue.id)}">
          <p class="ms-check-head"><span class="ms-check-type">${escapeHtml(issue.kind_label || issue.kind)}</span>${low ? '<span class="ms-check-confidence" data-i18n="low confidence">low confidence</span>' : ''}</p>
          <p class="ms-check-message">${sceneLabel(chapter, issue)} ${escapeHtml(issue.message)}</p>
          ${excerptHtml(issue)}${actionButtons(issue)}
        </div>`;
    }

    /* The report leads with what to do next: what needs the author's
       attention, what the checks could not do (and Retry), and the context
       the book has not established yet (and where to establish it). The
       detailed coverage stays below, folded. */
    function nextActionsHtml(report, shown, low) {
      const totals = report.totals || {};
      const chapters = report.chapters || [];
      const rows = [];
      const attention = [
        shown ? counted(shown, '1 finding', '{count} findings') : '',
        totals.unresolved_links ? counted(totals.unresolved_links, '1 unresolved reference', '{count} unresolved references') : '',
        totals.below_target ? counted(totals.below_target, '1 chapter below target', '{count} chapters below target') : '',
      ].filter(Boolean);
      const first = chapters.find(chapter => (chapter.scene_issues || []).some(issue => low.show || issue.confidence !== 'low')
        || (chapter.unresolved_links || []).length || chapter.below_target);
      if (attention.length) {
        rows.push(`<div class="ms-next-row" data-next="attention"><p><strong data-i18n="Needs attention">Needs attention</strong> ${escapeHtml(attention.join(' · '))}</p>${first
          ? `<button type="button" class="ms-check-action" data-open-chapter="${escapeHtml(first.file)}">${escapeHtml(t('Open “{title}”', { title: first.title }))}</button>` : ''}</div>`);
      }
      const checks = report.coverage?.checks || [];
      const failed = checks.filter(row => ['unavailable', 'failed'].includes(row.status) && row.id !== 'historical_state');
      if (failed.length || low.count) {
        const said = [
          ...failed.map(row => `${row.label}: ${row.reason || t('could not run')}`),
          low.count && !low.show ? counted(low.count, '1 low-confidence finding hidden', '{count} low-confidence findings hidden') : '',
        ].filter(Boolean);
        rows.push(`<div class="ms-next-row" data-next="limits"><p><strong data-i18n="Known limits">Known limits</strong> ${escapeHtml(said.join(' · '))}</p>${failed.length
          ? '<button type="button" class="ms-check-action" data-check-retry data-i18n="Retry checks">Retry checks</button>' : ''}</div>`);
      }
      const history = checks.find(row => row.id === 'historical_state' && row.status === 'unavailable');
      const journeys = chapters.flatMap(chapter => (chapter.journeys || [])
        .filter(journey => journey.status !== 'available').map(journey => ({ chapter, journey })));
      if (history || journeys.length) {
        const year = history?.context?.year;
        const said = [
          history ? `${history.label}: ${history.reason || t('not established')}` : '',
          journeys.length ? counted(journeys.length, '1 scene journey needs context', '{count} scene journeys need context') : '',
        ].filter(Boolean);
        const action = history && Number.isFinite(Number(year)) && typeof deps.openChronicleYear === 'function'
          ? `<button type="button" class="ms-check-action" data-check-history-year="${escapeHtml(String(year))}" data-check-history-branch="${escapeHtml(history.context.branch || 'canon')}">${escapeHtml(t('Establish the map for {year}', { year: String(year) }))}</button>`
          : journeys.length ? `<button type="button" class="ms-check-action" data-open-chapter="${escapeHtml(journeys[0].chapter.file)}">${escapeHtml(t('Open “{title}”', { title: journeys[0].chapter.title }))}</button>` : '';
        rows.push(`<div class="ms-next-row" data-next="context"><p><strong data-i18n="Context missing">Context missing</strong> ${escapeHtml(said.join(' · '))}</p>${action}</div>`);
      }
      if (!rows.length) {
        rows.push('<div class="ms-next-row" data-next="clear"><p><strong data-i18n="Nothing needs attention">Nothing needs attention</strong></p></div>');
      }
      return `<section class="manuscript-checks-next" aria-label="What to do next" data-i18n-attrs="aria-label">${rows.join('')}</section>`;
    }

    function journeyCalendarHtml(chapters) {
      const rows = chapters.flatMap(chapter => (chapter.journey_calendar || []).map(scene => ({ chapter, scene })));
      const first = rows.find(({ scene }) => scene.status === 'impossible');
      const number = value => deviceNumber(Math.round(value * 100) / 100);
      const date = scene => [
        scene.year == null ? '' : t('Year {year}', { year: number(scene.year) }),
        t('Day {day}', { day: number(scene.day) }),
        scene.hour == null ? '' : t('Hour {hour}', { hour: number(scene.hour) }),
      ].filter(Boolean).join(' · ');
      const season = {
        annual: t('Typical year'), spring: t('Spring'), midsummer: t('Midsummer'),
        autumn: t('Autumn'), midwinter: t('Midwinter'),
      };
      const statuses = {
        exception: t('Journey exception'), parallel: t('Parallel scene'), flashback: t('Flashback'),
        out_of_order: t('Arrival precedes the previous scene'), missing_place: t('A saved place is missing'),
        no_departure: t('No preceding departure'), same_place: t('Same place'),
        needs_mode: t('Choose a mode to measure it'), unavailable: t('Route unavailable'),
        missing_date: t('A comparable departure date is missing'), fits: t('Arrival fits'),
        impossible: t('Impossible arrival'),
      };
      const sceneTitle = scene => scene.title || t('Scene {number}', { number: number(scene.index + 1) });
      const html = rows.map(row => {
        const { chapter, scene } = row;
        const name = sceneTitle(scene);
        const places = scene.origin && scene.place && scene.origin !== scene.place
          ? t('{from} to {to}', { from: scene.origin, to: scene.place })
          : scene.place || t('A saved place is missing');
        const duration = scene.travel_days == null ? '' : t('Travel time · {days} days', { days: number(scene.travel_days) });
        const available = scene.elapsed_days == null ? '' : t('Available time · {days} days', { days: number(scene.elapsed_days) });
        const exception = scene.exception === 'time_jump' ? t('Intentional time jump')
          : scene.exception === 'unusual_travel' ? t('Unusual travel') : '';
        const status = row === first ? t('First impossible arrival') : (exception || statuses[scene.status] || statuses.unavailable);
        return `<li class="ms-journey-calendar-row" data-journey-status="${escapeHtml(scene.status)}"${row === first ? " data-journey-first" : ""}>
          <button type="button" class="ms-check-action" data-open-chapter="${escapeHtml(chapter.file)}" data-journey-scene="${escapeHtml(scene.scene)}">${escapeHtml(`${chapter.title} · ${name}`)}</button>
          <div>${escapeHtml([date(scene), scene.pov, places].filter(Boolean).join(' · '))}</div>
          <div>${escapeHtml([duration, season[scene.season], available].filter(Boolean).join(' · '))}</div>
          <strong>${escapeHtml(status)}</strong>
        </li>`;
      });
      return `<details class="manuscript-checks-kept ms-journey-calendar"${first ? ' open' : ''}>
        <summary>${escapeHtml(t('Journey calendar'))}</summary>
        ${rows.length ? `<ol>${html.join('')}</ol>` : `<p>${escapeHtml(t('Add scene dates to compare journeys.'))}</p>`}
      </details>`;
    }

    function renderChecks() {
      const body = el(ids.checksBody);
      const run = el(ids.checksRun);
      const book = currentBook();
      if (run) {
        run.disabled = !book || view.checksBusy;
        run.textContent = view.checksBusy ? t('Checking…') : t('Run checks');
      }
      if (!body) return;
      const report = view.checks;
      if (!report || report.book !== book?.id) {
        body.innerHTML = book ? '' : '<p class="manuscript-checks-note" data-i18n="Open a book to check it.">Open a book to check it.</p>';
        return;
      }
      const showLow = Boolean(view.checksShowLow);
      const totals = report.totals || {};
      const open = (report.chapters || []).flatMap(chapter => chapter.scene_issues || []);
      const low = open.filter(issue => issue.confidence === 'low').length;
      const shown = showLow ? open.length : open.length - low;
      const parts = [];
      if (report.fresh === false) {
        parts.push(`<p class="manuscript-checks-status" role="status"><strong data-i18n="Checks are out of date.">Checks are out of date.</strong> ${escapeHtml(report.stale_reason || t('The inputs changed while these checks ran.'))} <button type="button" class="ms-check-action" data-check-retry data-i18n="Run checks again">Run checks again</button></p>`);
      }
      parts.push(nextActionsHtml(report, shown, { count: low, show: showLow }));
      if ((report.chapters || []).some(chapter => Array.isArray(chapter.journey_calendar))) {
        parts.push(journeyCalendarHtml(report.chapters));
      }
      const coverage = report.coverage;
      if (coverage) {
        const missing = (coverage.checks || []).filter(row => ['unavailable', 'failed'].includes(row.status));
        parts.push(`<p class="manuscript-checks-status" role="status"><strong>${escapeHtml(coverage.complete ? t('Checks completed') : t('Checks are incomplete'))}</strong>${missing.length ? ` · ${escapeHtml(counted(missing.length, '1 check could not run.', '{count} checks could not run.'))}` : ''}</p>`);
        const status = { checked: t('Checked'), not_applicable: t('Nothing eligible'), unavailable: t('Not checked'), failed: t('Failed') };
        parts.push(`<details class="manuscript-checks-kept"><summary data-i18n="Check coverage">Check coverage</summary>${(coverage.checks || []).map(row => `<p class="manuscript-checks-item"><strong>${escapeHtml(row.label)}</strong> · ${escapeHtml(status[row.status] || row.status)}${row.checked ? ` · ${escapeHtml(t('{count} examined', { count: deviceNumber(Number(row.checked)) }))}` : ''}${row.reason ? `<br>${escapeHtml(row.reason)}` : ''}</p>`).join('')}</details>`);
      }
      parts.push(`<p class="manuscript-checks-summary">${escapeHtml(counted(shown, '1 finding', '{count} findings'))} · `
        + `${escapeHtml(counted(totals.unresolved_links || 0, '1 unresolved reference', '{count} unresolved references'))} · `
        + `${escapeHtml(counted(totals.below_target || 0, '1 chapter below target', '{count} chapters below target'))}</p>`);
      if (low) {
        parts.push(`<label class="manuscript-checks-low"><input type="checkbox" data-checks-low${showLow ? ' checked' : ''}> ${escapeHtml(counted(low, 'Show 1 low-confidence finding', 'Show {count} low-confidence findings'))}</label>`);
      }
      const undo = view.checksUndo;
      if (undo && undo.book === book.id) {
        parts.push(`<p class="manuscript-checks-status" role="status">${escapeHtml(undo.text)} <button type="button" class="ms-check-action" data-check-undo data-i18n="Undo">Undo</button></p>`);
      }
      for (const chapter of report.chapters || []) {
        const visible = (chapter.scene_issues || []).filter(issue => showLow || issue.confidence !== 'low');
        const folded = (chapter.scene_issues || []).length - visible.length;
        const count = (chapter.unresolved_links?.length || 0) + visible.length;
        const state = report.fresh === false ? 'out of date' : chapter.complete === false ? 'not fully checked'
          : count ? escapeHtml(t('{count} to look at', { count })) : folded ? escapeHtml(counted(folded, '1 low-confidence finding', '{count} low-confidence findings')) : escapeHtml(t('clear'));
        parts.push(`<section class="manuscript-checks-chapter">
          <h4><button type="button" class="manuscript-checks-open" data-open-chapter="${escapeHtml(chapter.file)}">${escapeHtml(chapter.title)}</button>
            <span>${state}</span></h4>`);
        if (chapter.suggested_words) {
          const say = globalThis.AtlasInterfaceLanguage?.t;
          const line = '{count} suggested words are checked once they are accepted.';
          parts.push(`<p class="manuscript-checks-item ms-checks-suggested">${escapeHtml(say ? say(line, { count: deviceNumber(Number(chapter.suggested_words)) })
            : line.replace('{count}', deviceNumber(Number(chapter.suggested_words))))}</p>`);
        }
        if (chapter.below_target) {
          parts.push(`<p class="manuscript-checks-item">${escapeHtml(t('{words} of a {target}-word target.', { words: formatWords(chapter.words), target: deviceNumber(Number(chapter.target_words)) }))}</p>`);
        }
        for (const link of chapter.unresolved_links || []) {
          const meant = (link.suggestions || []).map(title => `<span class="manuscript-wikilink">${escapeHtml(title)}</span>`);
          parts.push(`<p class="manuscript-checks-item" data-review-reference="${escapeHtml(link.target)}" data-review-chapter="${escapeHtml(chapter.file)}"><span class="manuscript-wikilink">${escapeHtml(link.target)}</span> ${escapeHtml(link.kind === 'figure' ? t('is not an available map or plan of this world.') : t('has no page in the vault.'))}${meant.length ? ` ${escapeHtml(t('Did you mean {options}?', { options: '\u0000' })).replace('\u0000', meant.join(` ${escapeHtml(t('or'))} `))}` : ''}</p>`);
        }
        for (const issue of visible) parts.push(findingHtml(chapter, issue));
        const uncertain = (chapter.journeys || []).filter(journey => journey.status !== 'available');
        if (uncertain.length) parts.push(`<details class="manuscript-checks-kept"><summary>${escapeHtml(counted(uncertain.length, '1 scene journey needs context', '{count} scene journeys need context'))}</summary>${uncertain.map(journey => `<p class="manuscript-checks-item">${escapeHtml(journey.reason || journey.chronology_note || t('This journey could not be checked.'))}</p>`).join('')}</details>`);
        parts.push('</section>');
      }
      const settled = (report.chapters || []).flatMap(chapter =>
        (chapter.settled || []).map(issue => ({ chapter, issue })));
      if (settled.length) {
        parts.push(`<details class="manuscript-checks-kept"><summary>${escapeHtml(counted(settled.length, '1 finding settled by your log', '{count} findings settled by your log'))}</summary>`
          + settled.map(({ chapter, issue }) => `<div class="manuscript-checks-item ms-check-settled" data-finding="${escapeHtml(issue.id)}">
              <p class="ms-check-message">${sceneLabel(chapter, issue)} ${escapeHtml(issue.message)}</p>
              <p class="ms-check-excerpt">${escapeHtml(issue.settled?.by === 'overrides' ? t('Your lore edits') : t('Continuity Log'))}: “${escapeHtml(issue.settled?.line || '')}”</p>
            </div>`).join('')
          + '</details>');
      }
      const accepted = (report.chapters || []).flatMap(chapter =>
        (chapter.accepted || []).map(issue => ({ chapter, issue })));
      if (accepted.length) {
        parts.push(`<details class="manuscript-checks-kept"><summary>${escapeHtml(counted(accepted.length, '1 finding you accepted', '{count} findings you accepted'))}</summary>`
          + accepted.map(({ chapter, issue }) => `<div class="manuscript-checks-item ms-check-accepted" data-finding="${escapeHtml(issue.id)}">
              <p class="ms-check-message">${sceneLabel(chapter, issue)} ${escapeHtml(issue.message)}</p>
              <p class="ms-check-actions"><button type="button" class="ms-check-action" data-check-restore="${escapeHtml(issue.id)}" title="Report this finding again" data-i18n="Restore" data-i18n-attrs="title">Restore</button></p>
            </div>`).join('')
          + '</details>');
      }
      body.innerHTML = parts.join('');
      scheduleFreshness();
    }

    /* Accept and Restore move one finding between the lists here and on
       disk; the report is not rebuilt, so nothing else in the list moves. */
    async function acceptFinding(id, accept = true) {
      const found = findingById(id);
      const book = currentBook();
      if (!found || !book || view.checks?.fresh === false) return null;
      const { chapter, issue } = found;
      const result = await runCommand(accept
        ? { action: 'accept_finding', book: book.id, checks_fingerprint: view.checks?.input_fingerprint,
            finding: { id, kind: issue.kind, chapter: chapter.file, label: issue.label, message: issue.message } }
        : { action: 'restore_finding', book: book.id, id, checks_fingerprint: view.checks?.input_fingerprint });
      if (!result || view.checks?.book !== book.id) return null;
      if (result.checks_fresh === true) view.checks.input_fingerprint = result.checks_fingerprint;
      else if (result.checks_fresh === false) invalidateChecks();
      const from = accept ? 'scene_issues' : 'accepted';
      const to = accept ? 'accepted' : 'scene_issues';
      chapter[from] = (chapter[from] || []).filter(row => row.id !== id);
      chapter[to] = [...(chapter[to] || []), issue]
        .sort((a, b) => (a.scene_index ?? 0) - (b.scene_index ?? 0));
      const totals = view.checks.totals || {};
      totals.scene_issues = Math.max(0, (totals.scene_issues || 0) + (accept ? -1 : 1));
      totals.accepted = Math.max(0, (totals.accepted || 0) + (accept ? 1 : -1));
      if (issue.confidence === 'low') totals.low_confidence = Math.max(0, (totals.low_confidence || 0) + (accept ? -1 : 1));
      renderChecks();
      return result;
    }

    async function addTravelDays(id) {
      if (view.checks?.fresh === false) return null;
      const found = findingById(id);
      const book = currentBook();
      const action = found?.issue.actions?.find(row => row.kind === 'add_days');
      if (!action || !book) return null;
      const result = await runCommand({ action: 'add_travel_days', book: book.id, chapter: action.chapter,
                                        scene: action.scene, days: action.days, checks_fingerprint: view.checks.input_fingerprint });
      const moved = result?.travel_days;
      if (!moved) return null;
      const when = row => (row.year !== null && row.year !== undefined
        ? t('day {day}, year {year}', { day: row.day, year: row.year }) : t('day {day}', { day: row.day }));
      view.checksUndo = { book: book.id, chapter: moved.chapter, scene: moved.scene, before: moved.before,
                          text: t('{scene} of {chapter} moved from {before} to {after}.', { scene: found.issue.label, chapter: found.chapter.title, before: when(moved.before), after: when(moved.after) }) };
      announceInteraction('saved', t('Travel days added'), view.checksUndo.text);
      await runChecks({ quiet: true });
      return moved;
    }

    async function undoTravelDays() {
      const undo = view.checksUndo;
      const book = currentBook();
      if (!undo || !book || undo.book !== book.id) return null;
      const result = await runCommand({ action: 'set_scene', book: book.id, chapter: undo.chapter, scene: undo.scene,
                                        details: { day: undo.before.day, year: undo.before.year } });
      if (!result) return null;
      view.checksUndo = null;
      announceInteraction('saved', t('Travel days taken back'), t('The scene is back on its own day.'));
      await runChecks({ quiet: true });
      return result;
    }

    async function onChecksClick(event) {
      const target = event?.target;
      if (target?.closest?.('[data-check-retry]')) { await runChecks(); return; }
      if (target?.closest?.('[data-check-renames]')) { await openContinuityReview('names'); return; }
      const history = target?.closest?.('[data-check-history-year]');
      if (history) {
        if (!await flush() || typeof deps.openChronicleYear !== 'function') return;
        try { await deps.openChronicleYear(Number(history.dataset.checkHistoryYear), history.dataset.checkHistoryBranch || 'canon'); }
        catch (error) { announceInteraction('unavailable', t('The dated map could not open'), error.message); }
        return;
      }
      const route = target?.closest?.('[data-check-route]');
      if (route) {
        if (!await flush()) return;
        const action = findingById(route.dataset.checkRoute)?.issue.actions?.find(row => row.kind === 'route');
        if (action && typeof deps.showRoute === 'function') await deps.showRoute(action);
        return;
      }
      const days = target?.closest?.('[data-check-days]');
      if (days) { await addTravelDays(days.dataset.checkDays); return; }
      const accept = target?.closest?.('[data-check-accept]');
      if (accept) { await acceptFinding(accept.dataset.checkAccept, true); return; }
      const restore = target?.closest?.('[data-check-restore]');
      if (restore) { await acceptFinding(restore.dataset.checkRestore, false); return; }
      if (target?.closest?.('[data-check-undo]')) { await undoTravelDays(); return; }
      const button = target?.closest?.('[data-open-chapter]');
      if (!button || !view.bookId) return;
      const file = button.dataset.openChapter;
      if (button.dataset.journeyScene !== undefined) {
        if (view.chapter?.chapter !== file && !await openChapter(view.bookId, file)) return;
        hub.selectScene?.(button.dataset.journeyScene, { reveal: true });
        return;
      }
      if (button.dataset.sceneJump === undefined) {
        openChapter(view.bookId, file);
        return;
      }
      if (view.chapter?.chapter !== file && !await openChapter(view.bookId, file)) return;
      hub.jumpToScene?.(Number(button.dataset.sceneJump));
    }

    // ------------------------------------------------------------------
    // Wiring
    // ------------------------------------------------------------------

    function bind() {
      listen(el('manuscript-plan-art'), 'change', event => {
        const target = event?.target;
        if (target?.dataset?.headingArt) { setChapterArt(target.dataset.headingArt, target.value); return; }
        if (target?.id === 'manuscript-plan-art-file') {
          const file = target.files?.[0];
          target.value = '';
          if (file) uploadChapterArt(file);
        }
      });
      listen(el(ids.chapterStatus), 'change', event => {
        setChapterStatus(event?.target?.value);
      });
      listen(el(ids.target), 'change', event => {
        setChapterTarget(event?.target?.value);
      });
      for (const id of [ids.planPov, ids.planSetting, ids.planLabels, ids.planPart, ids.planSynopsis, ids.planNotes]) {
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
      const trashShortcut = el(ids.trashOpen);
      if (!trashShortcut?.hasAttribute?.('data-side-tab')) {
        // Its menu closes behind it; the keyboard goes into the panel.
        listen(trashShortcut, 'click', () => { setSideTab('trash'); el(ids.sideClose)?.focus?.(); });
      }
      listen(el(ids.sideClose), 'click', () => { setSideOpen(false); hub.landFocus?.(); });
      // Review across all chapters (web/continuity-review.js), from Book tools.
      listen(el(ids.renameReview), 'click', () => { openContinuityReview('names'); });
      listen(el(ids.refreshMaps), 'click', () => { openContinuityReview('maps'); });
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
      listen(el('manuscript-style-undo'), 'click', () => {
        if (previousStyle?.world === view.worldId && previousStyle.book === view.bookId)
          setBookStyle(previousStyle.before, true);
      });
      listen(el(ids.sideStyle), 'input', event => {
        const control = event?.target;
        if (control?.dataset?.styleKey !== 'font_size') return;
        renderSample({...currentStyle(), font_size: Number(control.value)});
        const sizeValue = el(ids.styleSizeValue);
        if (sizeValue) sizeValue.textContent = `${control.value}px`;
      });
      listen(el(ids.alsoByFill), 'click', () => { fillAlsoBy(); });
      listen(el('manuscript-ebook-cover-file'), 'change', event => {
        const file = event?.target?.files?.[0];
        event.target.value = '';
        if (file) uploadEbookCover(file);
      });
      listen(el('manuscript-book-map'), 'click', event => {
        const button = event?.target?.closest?.('[data-book-map]');
        if (button && !button.disabled) bookMap(button.dataset.bookMap, button);
      });
      listen(el(ids.checksRun), 'click', () => { runChecks(); });
      listen(el(ids.checksBody), 'click', onChecksClick);
      listen(el(ids.checksBody), 'change', event => {
        if (event?.target?.dataset?.checksLow === undefined) return;
        view.checksShowLow = Boolean(event.target.checked);
        renderChecks();
      });
      listen(el('manuscript-find-scope'), 'change', () => scheduleBookSearch(view.bookSearch));
      listen(el(ids.bookSearch), 'input', event => {
        scheduleBookSearch(event?.target?.value);
      });
      listen(el(ids.searchResults), 'click', event => {
        const button = event?.target?.closest?.('[data-search-chapter]');
        if (!button || !view.bookId) return;
        if (button.dataset.searchBook === view.bookId && button.dataset.searchChapter === view.chapter?.chapter) {
          const pattern = hub.findPattern(view.bookSearch);
          if (pattern) ctx.editor.surface?.findNext?.(pattern);
        } else openChapter(button.dataset.searchBook || view.bookId, button.dataset.searchChapter);
      });
      if (globalThis.window?.addEventListener) {
        listen(globalThis.window, 'atlas:fonts-changed', () => {
          renderStyleForm();
          applyStyle();
        });
      }
      // The fonts module fetches its own list (author-fonts.js falls back to fetch).
      globalThis.AtlasAuthorFonts?.ensureLoaded?.(null, document);
    }

    function dispose() {
      ++searchRevision;
      if (detailsTimer) { cancel(detailsTimer); detailsTimer = null; }
      if (searchTimer) { cancel(searchTimer); searchTimer = null; }
      if (checksTimer) { cancel(checksTimer); checksTimer = null; }
    }

    const panels = {
      setSideOpen, setSideTab, renderSide,
      renderPlan, renderPlanStatus, renderPlanArt, setChapterStatus, setChapterTarget,
      saveChapterDetails, flushChapterDetails, detailsPending, cancelDetails, scheduleDetailsSave,
      renderSearch, searchBook, scheduleBookSearch, replaceAllInChapter,
      applyStyle, setBookStyle, renderStyleForm, setEditorZoom, stepEditorZoom,
      runChecks, openReview, renderChecks, invalidateChecks, checkFreshness, acceptFinding, addTravelDays, undoTravelDays,
      bindPanels: bind, disposePanels: dispose,
    };
    Object.assign(hub, panels);
    return panels;
  }

  return Object.freeze({ create });
}));
