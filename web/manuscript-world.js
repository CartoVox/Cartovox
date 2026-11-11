/* Manuscript world panel: the world's own dossier beside the prose.

   A wiki link in the chapter, a search in the panel, or a hand-over from
   the Compendium opens a gazetteer dossier and the vault page behind it. The
   brief can be copied or pinned to the chapter notes; a located entry can
   be shown on the map. The search and dossier renderers live in
   gazetteer.js; this module only drives them for the manuscript. */
(function attachAtlasManuscriptWorld(root, factory) {
  const text = typeof module === 'object' && module.exports ? require('./manuscript-text.js') : root.AtlasManuscriptText;
  const gazetteer = typeof module === 'object' && module.exports
    ? (() => { try { return require('./gazetteer.js'); } catch (error) { return null; } })()
    : (root.AtlasGazetteer || null);
  const api = factory(text, gazetteer);
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasManuscriptWorld = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function manuscriptWorldModule(Text, gazetteerKit) {
  'use strict';
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

  const { chapterLinks, resolveLinkTarget, encodePath, figureSrc } = Text;
  // Write can resume before the lazily loaded World scripts on a page reload.
  // Resolve the shared kit when used, rather than keeping an absent kit forever.
  const getGazetteerKit = () => gazetteerKit || globalThis.AtlasGazetteer;
  const searchWorld = (...args) => getGazetteerKit()?.searchWorld(...args) || [];
  const gazetteerIdFor = (...args) => getGazetteerKit()?.gazetteerIdFor(...args) || null;

  function create(ctx) {
    const { view, ids, hub, deps, el, listen } = ctx;
    const trackWork = (task, options) => Helpers.trackWork(task, options);
    const { request, escapeHtml, announceInteraction, renderMarkdown, openCodexArticle,
            openGazetteerInCodex, switchTab, focusMap, copyText } = deps;

    const api = (...args) => hub.api(...args);
    const gazetteerUrl = (...args) => hub.gazetteerUrl(...args);
    const loadLinkTargets = (...args) => hub.loadLinkTargets(...args);
    const loadGazetteer = (...args) => hub.loadGazetteer(...args);
    const rememberSide = (...args) => hub.rememberSide(...args);
    const renderSide = (...args) => hub.renderSide(...args);
    const setSideOpen = (...args) => hub.setSideOpen(...args);
    const scheduleDetailsSave = (...args) => hub.scheduleDetailsSave(...args);
    const insertFigure = (...args) => hub.insertFigure(...args);

    let sideSequence = 0;
    let refreshingIndex = false;

    /* Bring the opened entry's title into sight in the panel (gazetteer.js
       does the same for the Compendium view). The title takes the keyboard focus
       when the author opened the entry from the panel itself; a hand-over
       from the chapter (`reveal`) scrolls but leaves the caret in the prose. */
    function showTitle(focus) {
      getGazetteerKit()?.revealNode?.(el(ids.sideTitle), { focus });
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
      const [targets, gazetteer] = await Promise.all([loadLinkTargets(), loadGazetteer()]);
      if (sequence !== sideSequence) return null;
      const row = resolveLinkTarget(targets, target);
      const entryId = gazetteerIdFor(gazetteer, row ? row.title : target);
      if (entryId) {
        await openGazetteerEntry(entryId, { pagePath: row ? row.path : '', sequence, focus: !reveal });
        return view.sidePage;
      }
      view.sideDossier = null;
      if (!row) {
        view.sidePage = { title: String(target || ''), missing: true, markdown: '', kind: '', label: '' };
        renderSide();
        showTitle(!reveal);
        return view.sidePage;
      }
      view.sidePage = { ...row, loading: true, markdown: '' };
      renderSide();
      showTitle(!reveal);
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

    /* Open the dossier for one gazetteer id, and the vault page behind it
       when there is one. `sequence` lets a caller that already claimed the
       panel hand its turn over instead of taking a new one. */
    async function openGazetteerEntry(entryId, { reveal = false, pagePath = '', sequence = null,
                                                 focus = !reveal } = {}) {
      if (!view.worldId || !entryId) return null;
      const turn = sequence ?? ++sideSequence;
      if (reveal) {
        view.sideTab = 'world';
        if (!view.sideOpen) view.sideOpen = true;
        rememberSide();
      }
      view.sideDossier = null;
      view.sidePage = { title: '', path: pagePath || '', kind: 'gazetteer', label: 'Reading the world…', loading: true, markdown: '' };
      renderSide();
      showTitle(false);
      let result;
      try {
        result = await api(gazetteerUrl(view.worldId, '/entry', { id: entryId }));
      } catch (error) {
        result = { ok: false, status: 0, body: { error: error.message } };
      }
      if (turn !== sideSequence) return null;
      if (!result.ok || !Array.isArray(result.body?.sections)) {
        view.sidePage = { title: String(entryId), path: '', kind: '', label: '', missing: true, failed: true, markdown: '' };
        announceInteraction('failed', 'The world could not answer', result.body?.error || 'The dossier could not be read.');
        renderSide();
        return null;
      }
      const dossier = result.body;
      const page = (dossier.pages || []).find(row => /^codex\//.test(String(row.path || '')))
        || (pagePath ? { path: pagePath, title: dossier.name } : null);
      view.sideDossier = dossier;
      view.sidePage = {
        title: dossier.name, path: page ? page.path : '', kind: dossier.kind, label: dossier.kind_label,
        missing: !page, loading: Boolean(page), failed: false, markdown: '',
      };
      renderSide();
      showTitle(focus);
      if (page) {
        let markdown = '';
        let failed = false;
        try {
          const response = await request(
            `/api/worlds/${encodeURIComponent(view.worldId)}/file/${encodePath(page.path)}`);
          if (!response.ok) failed = true;
          else markdown = await response.text();
        } catch (error) {
          failed = true;
        }
        if (turn !== sideSequence) return null;
        view.sidePage = { ...view.sidePage, markdown, failed, loading: false };
        renderSide();
      }
      return dossier;
    }

    function openWorldRow(row) {
      if (!row) return null;
      view.sideQuery = '';
      const search = el(ids.sideSearch);
      if (search) search.value = '';
      if (row.gazetteerId) return openGazetteerEntry(row.gazetteerId, { pagePath: row.path || '' });
      return openLinkTarget(row.path || row.title);
    }

    async function copyBrief() {
      const dossier = view.sideDossier;
      if (!dossier?.brief_markdown) return false;
      try {
        if (typeof copyText !== 'function') throw new Error('No clipboard');
        await copyText(dossier.brief_markdown);
        announceInteraction('completed', 'Brief copied', `${dossier.name} is on the clipboard as Markdown.`);
        return true;
      } catch (error) {
        announceInteraction('failed', 'Brief not copied', error.message || 'The clipboard is not available.');
        return false;
      }
    }

    /* Keep the dossier with the chapter: appended to its private notes, which
       stay in the manifest and never reach an export. */
    function pinBriefToNotes() {
      const dossier = view.sideDossier;
      const notes = el(ids.planNotes);
      if (!dossier?.brief_markdown || !view.chapter || !notes) return false;
      const existing = String(notes.value || '');
      if (existing.includes(dossier.brief_markdown.trim())) {
        announceInteraction('completed', 'Already pinned', `${dossier.name} is in this chapter's notes.`);
        return true;
      }
      notes.value = (existing.trim() ? `${existing.replace(/\s+$/, '')}\n\n` : '') + dossier.brief_markdown;
      scheduleDetailsSave();
      announceInteraction('completed', 'Pinned to chapter notes', `${dossier.name} now travels with this chapter's plan.`);
      return true;
    }

    function showDossierOnMap() {
      const location = view.sideDossier?.location;
      if (!location || typeof focusMap !== 'function') return false;
      focusMap(location.lat, location.lon);
      return true;
    }

    function dossierRenderers() {
      const kit = getGazetteerKit();
      if (!kit) return null;
      return kit.renderers({
        escapeHtml,
        figureSrc: path => figureSrc(view.worldId, path),
        canInsertFigure: Boolean(view.chapter),
        canAddCharacter: Boolean(view.worldId),
      });
    }

    function dossierHtml(dossier) {
      const draw = dossierRenderers();
      return draw && dossier ? draw.dossierHtml(dossier) : '';
    }

    function quickStartHtml() {
      const draw = dossierRenderers();
      return draw ? draw.quickStartHtml(view.gazetteer) : '';
    }

    /* The World tab: search results, the empty state with this chapter's
       mentions, and the open dossier with its vault page. */
    function renderWorld() {
      hub.renderCharacterFacts?.();
      const groups = el(ids.sideGroups);
      if (groups && typeof groups.querySelectorAll === 'function') {
        groups.querySelectorAll('[data-group]').forEach(button => {
          const active = String(button.dataset.group || '') === view.sideGroup;
          button.classList.toggle('active', active);
          button.setAttribute('aria-pressed', active ? 'true' : 'false');
        });
      }
      const results = el(ids.sideResults);
      if (results) {
        const query = view.sideQuery.trim();
        if (!query && !view.sideGroup) {
          results.innerHTML = '';
        } else if (!view.linkTargets || (!view.gazetteer && view.gazetteerWorld !== view.worldId)) {
          results.innerHTML = '<li class="manuscript-link-empty">Reading the world…</li>';
          Promise.all([loadLinkTargets(), loadGazetteer()]).then(() => {
            if (!view.gazetteer) view.gazetteerWorld = view.worldId;
            renderSide();
          });
        } else {
          // The world was rebuilt since its names were read (a story pin
          // placed, a town renamed): read them again, and search the new
          // index once it is in.
          if (!refreshingIndex && hub.worldIndexStale?.()) {
            refreshingIndex = true;
            Promise.all([loadLinkTargets(), loadGazetteer()]).then(() => {
              refreshingIndex = false;
              if (!view.gazetteer) view.gazetteerWorld = view.worldId;
              renderSide();
            });
          }
          const rows = searchWorld(view.gazetteer, view.linkTargets, query, view.sideGroup, query ? 14 : 30);
          const draw = dossierRenderers();
          results.innerHTML = draw ? draw.resultsHtml(rows, { query })
            : `<li class="manuscript-link-empty">Nothing in the world or the vault answers to “${escapeHtml(query)}”.</li>`;
        }
      }
      const article = el(ids.sideArticle);
      const empty = el(ids.sideEmpty);
      const page = view.sidePage;
      if (article) article.classList?.toggle?.('hidden', !page);
      if (empty) {
        empty.classList?.toggle?.('hidden', Boolean(page));
        if (!page) {
          const mentions = chapterLinks(view.text);
          empty.innerHTML = (mentions.length
            ? `<p data-i18n="World pages mentioned in this chapter:">World pages mentioned in this chapter:</p><div class="manuscript-mentioned">${mentions.map(target => `<button type="button" class="btn btn-ghost btn-sm" data-world-link="${escapeHtml(target)}">${escapeHtml(target)}</button>`).join('')}</div>`
            : '<p>Search the world, or type <span class="manuscript-wikilink">[[</span> in the chapter.</p>')
            + quickStartHtml();
          if (!view.gazetteer && view.worldId && view.gazetteerWorld !== view.worldId) {
            loadGazetteer().then(() => {
              if (!view.gazetteer) view.gazetteerWorld = view.worldId;
              else if (!view.sidePage && view.sideOpen && view.sideTab === 'world') renderSide();
            });
          }
        }
      }
      if (!page) return;
      const dossier = view.sideDossier;
      const title = el(ids.sideTitle);
      if (title) title.textContent = page.title;
      const kind = el(ids.sideKind);
      if (kind) {
        kind.textContent = dossier ? (dossier.kind_label || 'Entry')
          : page.missing ? 'No page in the vault yet'
            : page.loading ? 'Loading…'
              : page.failed ? 'The page could not be read'
                : (page.label || 'Page');
      }
      const subtitle = el(ids.sideSubtitle);
      if (subtitle) {
        const say = dossier?.pronunciation || {};
        const bits = [];
        if (dossier?.subtitle) bits.push(dossier.subtitle);
        if (say.say) bits.push(`said ${say.say}${say.gloss ? `, “${say.gloss}”` : ''}`);
        subtitle.textContent = bits.join(' · ');
        subtitle.classList?.toggle?.('hidden', !bits.length);
      }
      const open = el(ids.sideOpen);
      if (open) open.disabled = Boolean((page.missing && !dossier) || page.loading || page.failed);
      const insert = el(ids.sideInsert);
      if (insert) insert.disabled = Boolean((page.missing && !dossier) || page.loading || page.failed
        || !view.chapter || view.conflict || view.draftBusy);
      const brief = el(ids.sideBrief);
      if (brief) brief.disabled = !dossier?.brief_markdown;
      const pin = el(ids.sidePin);
      if (pin) pin.disabled = !dossier?.brief_markdown || !view.chapter;
      const map = el(ids.sideMap);
      if (map) map.disabled = !dossier?.location || typeof focusMap !== 'function';
      const dossierBox = el(ids.sideDossier);
      if (dossierBox) dossierBox.innerHTML = dossier ? dossierHtml(dossier) : '';
      const body = el(ids.sideBody);
      if (!body) return;
      if (page.missing) {
        body.textContent = dossier ? ''
          : 'No page by this name yet. The link keeps until one exists.';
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

    function bind() {
      listen(el(ids.sideSearch), 'input', event => {
        view.sideQuery = String(event?.target?.value ?? '');
        renderSide();
      });
      listen(el(ids.sideResults), 'click', event => {
        const button = event?.target?.closest?.('[data-title]');
        if (!button) return;
        openWorldRow({ title: button.dataset.title, path: button.dataset.path || '',
                       gazetteerId: button.dataset.gazetteerId || null });
      });
      listen(el(ids.sideGroups), 'click', event => {
        const button = event?.target?.closest?.('[data-group]');
        if (!button) return;
        view.sideGroup = String(button.dataset.group || '');
        renderSide();
      });
      listen(el(ids.sideEmpty), 'click', event => {
        const entry = event?.target?.closest?.('[data-gazetteer-id]');
        if (entry) { openGazetteerEntry(entry.dataset.gazetteerId); return; }
        const button = event?.target?.closest?.('[data-world-link]');
        if (button) openLinkTarget(button.dataset.worldLink);
      });
      listen(el(ids.sideDossier), 'click', event => {
        if (getGazetteerKit()?.jumpToSection?.(event, el(ids.sideDossier))) return;
        const entry = event?.target?.closest?.('[data-gazetteer-id]');
        if (entry) { openGazetteerEntry(entry.dataset.gazetteerId); return; }
        const page = event?.target?.closest?.('[data-open-page]');
        if (page) { openLinkTarget(page.dataset.openPage); return; }
        const figure = event?.target?.closest?.('[data-insert-figure]');
        if (figure && !figure.disabled) { insertFigure(figure.dataset.insertFigure, figure.dataset.caption || ''); return; }
        const character = event?.target?.closest?.('[data-add-character]');
        if (character && !character.disabled) {
          const tongue = character.dataset.characterTongue || '';
          const name = character.dataset.addCharacter;
          // The button says it is working; on success the dossier replaces it.
          trackWork(() => hub.createCharacter(name, tongue ? { tongue } : {}), {
            control: character, working: 'Making the page…',
            notice: { title: `Still making a page for ${name}`,
                      detail: 'The character page is being written into the world\'s Compendium.' },
          }).then(made => { if (made) openGazetteerEntry(`characters:${made.id}`); });
        }
      });
      listen(el(ids.sideBrief), 'click', () => { copyBrief(); });
      listen(el(ids.sidePin), 'click', () => { pinBriefToNotes(); });
      listen(el(ids.sideMap), 'click', () => { showDossierOnMap(); });
      listen(el(ids.sideBody), 'click', event => {
        const link = event?.target?.closest?.('[data-wikilink]');
        if (!link) return;
        event.preventDefault?.();
        openLinkTarget(link.getAttribute('data-wikilink'));
      });
      listen(el(ids.sideOpen), 'click', () => {
        const page = view.sidePage;
        if (!page || (page.missing && !view.sideDossier)) return;
        if (view.sideDossier && typeof openGazetteerInCodex === 'function') {
          openGazetteerInCodex(view.sideDossier.id);
          return;
        }
        if (typeof openCodexArticle === 'function') openCodexArticle(page.title);
        switchTab('dossier');
      });
      listen(el(ids.sideInsert), 'click', () => {
        const page = view.sidePage;
        const surface = ctx.editor.surface;
        if (!page || (page.missing && !view.sideDossier) || page.loading || page.failed
            || !view.chapter || view.conflict || view.draftBusy || !surface) return;
        surface.insertLink?.(page.title);
        setSideOpen(false);
      });
    }

    const world = {
      openLinkTarget, openGazetteerEntry, openWorldRow,
      copyBrief, pinBriefToNotes, showDossierOnMap, renderWorld,
      bindWorld: bind,
    };
    Object.assign(hub, world);
    return world;
  }

  return Object.freeze({ create, searchWorld, gazetteerIdFor });
}));
