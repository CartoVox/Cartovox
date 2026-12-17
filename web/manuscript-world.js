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
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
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
      const stickyHeader = el(ids.side)?.querySelector?.('.manuscript-side-top');
      getGazetteerKit()?.revealNode?.(el(ids.sideTitle), { focus, stickyHeader });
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
      if (row?.kind === 'research' && hub.openResearch?.(row.path)) return null;
      // A generated page is the dossier of the entry filed there; its file
      // stem ("Aeledors Watch") need not be the entry's name.
      const ringId = deps.state?.activeWorldData?.ring_system?.active_ring_id;
      const pages = row?.path ? (gazetteer?.entries || []).filter(entry => entry.page === row.path) : [];
      const entryId = (ringId && pages.find(entry => entry.ring_id === ringId)?.id)
        || pages[0]?.id || gazetteerIdFor(gazetteer, row ? row.title : target, ringId);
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
        announceInteraction('failed', t('The world could not answer'), result.body?.error || t('The dossier could not be read.'));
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
            getGazetteerKit().onBody(`/api/worlds/${encodeURIComponent(view.worldId)}/file/${encodePath(page.path)}`, dossier.ring_id));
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
        if (typeof copyText !== 'function') throw new Error(t('No clipboard'));
        await copyText(dossier.brief_markdown);
        announceInteraction('completed', t('Brief copied'), t('{name} is on the clipboard as Markdown.', { name: dossier.name }));
        return true;
      } catch (error) {
        announceInteraction('failed', t('Brief not copied'), error.message || t('The clipboard is not available.'));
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
        announceInteraction('completed', t('Already pinned'), t('{name} is in this chapter’s notes.', { name: dossier.name }));
        return true;
      }
      notes.value = (existing.trim() ? `${existing.replace(/\s+$/, '')}\n\n` : '') + dossier.brief_markdown;
      scheduleDetailsSave();
      announceInteraction('completed', t('Pinned to chapter notes'), t('{name} now travels with this chapter’s plan.', { name: dossier.name }));
      return true;
    }

    function showDossierOnMap() {
      const location = view.sideDossier?.location;
      if (!location || typeof focusMap !== 'function') return false;
      const targetRing = view.sideDossier?.ring_id || '';
      if (targetRing && globalThis.AtlasFlatWorldMap?.instance?.switchRing) {
        Promise.resolve(globalThis.AtlasFlatWorldMap.instance.switchRing(targetRing))
          .then(() => focusMap(location.lat, location.lon), () => focusMap(location.lat, location.lon));
        return true;
      }
      focusMap(location.lat, location.lon);
      return true;
    }

    function dossierRenderers() {
      const kit = getGazetteerKit();
      if (!kit) return null;
      const ringId = view.sideDossier?.ring_id;
      const asset = url => ringId ? kit.onBody(url, ringId) : url;
      return kit.renderers({
        escapeHtml, worldId: view.worldId,
        figureSrc: path => asset(figureSrc(view.worldId, path)),
        fileSrc: path => asset(kit.loreFileUrl?.(view.worldId, path)),
        tongueFigureSrc: (kind, tongue) => asset(kit.tongueFigureUrl?.(view.worldId, kind, tongue)) ?? null,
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
      hub.renderCharacterArc?.();
      const groups = el(ids.sideGroups);
      if (groups && typeof groups.querySelectorAll === 'function') {
        groups.querySelectorAll('[data-group]').forEach(button => {
          const name = t(button.dataset.i18n || button.textContent);
          button.setAttribute('data-tip', button.dataset.group
            ? t('Show entries from {name} in the manuscript’s world reference panel.', {name}) : t('Search across every category in the manuscript’s world reference panel.'));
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
          results.innerHTML = '<li class="manuscript-link-empty" data-i18n="Reading the world…">Reading the world…</li>';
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
            : `<li class="manuscript-link-empty">${escapeHtml(t('Nothing in the world or the vault answers to “{query}”.', { query }))}</li>`;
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
          // Each page by the name the prose gives it, or its place's own
          // name: "Aeledor's Watch", not its file's "Aeledors Watch".
          const named = target => {
            const escaped = target.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
            const alias = String(view.text || '').match(new RegExp(`\\[\\[${escaped}(?:#[^\\]|\\n]*)?\\|([^\\]\\n]+)\\]\\]`));
            if (alias) return alias[1].trim();
            const path = resolveLinkTarget(view.linkTargets || [], target)?.path;
            const entry = path && (view.gazetteer?.entries || []).find(row => row.page === path);
            return entry?.name || target;
          };
          empty.innerHTML = (mentions.length
            ? `<p data-i18n="World pages mentioned in this chapter:">World pages mentioned in this chapter:</p><div class="manuscript-mentioned">${mentions.map(target => `<button type="button" class="btn btn-ghost btn-sm" data-world-link="${escapeHtml(target)}">${escapeHtml(named(target))}</button>`).join('')}</div>`
            : `<p>${escapeHtml(t('Search the world, or type {link} in the chapter.')).replace('{link}', '<span class="manuscript-wikilink">[[</span>')}</p>`)
            + (view.bookId ? `<p><button type="button" class="btn btn-ghost btn-sm" data-book-paths data-i18n="Paths through the book">${escapeHtml(pathsT('Paths through the book'))}</button></p>` : '')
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
        const baseKind = dossier ? (dossier.kind_label || t('Entry'))
          : page.missing ? t('No page in the vault yet')
            : page.loading ? t('Loading…')
              : page.failed ? t('The page could not be read')
                : (page.label || t('Page'));
        kind.textContent = dossier?.ring_name ? `${baseKind} · ${dossier.ring_name}` : baseKind;
      }
      const subtitle = el(ids.sideSubtitle);
      if (subtitle) {
        const say = dossier?.pronunciation || {};
        const bits = [];
        if (dossier?.subtitle) bits.push(dossier.subtitle);
        if (say.say) bits.push(`said ${say.say}${say.gloss ? `, “${say.gloss}”` : ''}`);
        subtitle.textContent = bits.join(' · ');
        // The name said aloud in its tongue (web/tongue-voice.js).
        const speaker = dossier ? (dossierRenderers()?.nameVoiceHtml?.(dossier) || '') : '';
        if (speaker) subtitle.insertAdjacentHTML?.('beforeend', speaker);
        subtitle.classList?.toggle?.('hidden', !bits.length && !speaker);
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
      // Suggest a name sits on a character's page.
      el('manuscript-side-names')?.classList?.toggle?.('hidden', dossier?.kind !== 'characters');
      const dossierBox = el(ids.sideDossier);
      if (dossierBox) {
        dossierBox.innerHTML = dossier ? dossierHtml(dossier) : '';
        getGazetteerKit()?.addSectionEdits?.(dossierBox, dossier);
      }
      const body = el(ids.sideBody);
      if (!body) return;
      if (page.missing) {
        body.textContent = dossier ? ''
          : t('No page by this name yet. The link keeps until one exists.');
        return;
      }
      if (page.loading || page.failed) {
        body.textContent = '';
        return;
      }
      // A page's properties block (Obsidian front matter) is the vault's
      // bookkeeping, not reading: it used to run into the page as prose.
      const markdown = String(page.markdown || '').replace(/^\uFEFF?---\r?\n[\s\S]*?\r?\n---[ \t]*(?:\r?\n|$)/, '');
      if (typeof renderMarkdown === 'function') {
        try {
          renderMarkdown(body, markdown);
          return;
        } catch (error) { /* fall through to plain text */ }
      }
      body.textContent = markdown;
    }

    /* --- Suggest a name (world/name_forge.py, the name-forge route) -----------
       A small picker of names drawn from the world's own tongues, for a
       person, a family, a place, a river, an inn or a ship, spoken by a
       tongue or by a realm's people. The forge already passes over every
       name the world holds (its places and character pages); the book's
       own cast and every name shown so far are passed over too, so a
       name is never offered twice. Picking a name runs the caller's
       action: the editor puts it in place of the selected words, a
       character's page copies it or makes it a page. Nothing is saved
       until the author picks. */
    const NAME_KINDS = Object.freeze([['person', 'Person'], ['family', 'Family or house'], ['town', 'Place'],
      ['river', 'River'], ['inn', 'Inn or tavern'], ['ship', 'Ship']]);
    const NAME_BATCH = 8;
    // A given name's forms (world/given_forms.py), and the pronouns a page
    // made from a name in one opens with.
    const NAME_FORMS = Object.freeze([['', 'Any'], ['feminine', 'Feminine'], ['masculine', 'Masculine'], ['neutral', 'Neutral']]);
    const FORM_PRONOUNS = Object.freeze({ feminine: 'she/her', masculine: 'he/him', neutral: 'they/them' });
    const picker = { node: null, choice: null, catalog: null, shown: [], actions: [], sequence: 0, back: null };

    function bookCast() {
      const names = new Set();
      const book = hub.currentBook?.();
      for (const chapter of book?.chapters || []) {
        for (const scene of chapter.scenes || []) {
          for (const name of [scene.pov, ...(scene.characters || [])]) if (String(name || '').trim()) names.add(String(name).trim());
        }
      }
      for (const row of [...(book?.character_arcs || []), ...(book?.character_facts || [])]) names.add(String(row.character || '').trim());
      names.delete('');
      return [...names];
    }

    function speakersOptions(catalog, chosen) {
      const tongues = (catalog?.tongues || []).map(row => `<option value="tongue:${escapeHtml(row.id)}"${chosen === `tongue:${row.id}` ? ' selected' : ''}>${escapeHtml(row.label)}</option>`);
      const realms = (catalog?.realms || []).filter(row => row.tongue).map(row => `<option value="realm:${escapeHtml(row.id)}"${chosen === `realm:${row.id}` ? ' selected' : ''}>${escapeHtml(t('People of {realm}', { realm: row.name }))}</option>`);
      return `<option value=""${chosen ? '' : ' selected'}>${escapeHtml(t('The world’s first tongue'))}</option>${tongues.join('')}${realms.length ? `<optgroup label="${escapeHtml(t('Realms'))}">${realms.join('')}</optgroup>` : ''}`;
    }

    /* Which speakers a character's page asks for: its tongue (an id or a
       label), else its realm (an id or a name), else its culture read as
       either, else the tongue the world's record of that culture speaks
       (the dossier's culture_tongue, world/gazetteer.py). */
    function speakersFor(catalog, wanted) {
      const fold = value => String(value || '').trim().toLocaleLowerCase();
      for (const value of [wanted.tongue, wanted.realm, wanted.culture].map(fold).filter(Boolean)) {
        const tongue = (catalog?.tongues || []).find(row => fold(row.id) === value || fold(row.label) === value);
        if (tongue) return `tongue:${tongue.id}`;
        const realm = (catalog?.realms || []).find(row => row.tongue && (fold(row.id) === value || fold(row.name) === value));
        if (realm) return `realm:${realm.id}`;
      }
      const spoken = (catalog?.tongues || []).find(row => fold(row.id) === fold(wanted.culture_tongue));
      return spoken && wanted.culture_tongue ? `tongue:${spoken.id}` : '';
    }

    function closeNamePicker() {
      if (!picker.node) return;
      picker.node.remove();
      picker.node = null;
      picker.sequence += 1;
      deps.document?.removeEventListener?.('mousedown', dismissNamePicker, true);
      const back = picker.back;
      picker.back = null;
      back?.focus?.();
    }

    function dismissNamePicker(event) {
      if (picker.node && !picker.node.contains(event.target)) closeNamePicker();
    }

    function renderNameRows(rows, note = '') {
      const list = picker.node?.querySelector('.ms-name-list');
      if (!list) return;
      list.innerHTML = rows.length ? rows.map((row, index) => `<li>
          <button type="button" class="ms-name-pick" data-name-pick="${index}"><b>${escapeHtml(row.name)}</b>
            <small>${escapeHtml([row.say, row.meaning ? `“${row.meaning}”` : ''].filter(Boolean).join(' · '))}</small></button>
          ${picker.actions.slice(1).map(([label], action) => `<button type="button" class="btn btn-ghost btn-sm" data-name-action="${action + 1}" data-name-row="${index}">${escapeHtml(label)}</button>`).join('')}
        </li>`).join('') : `<li class="ms-name-note">${escapeHtml(note || t('No more names in this tongue for that kind.'))}</li>`;
    }

    async function drawNames() {
      if (!picker.node || !view.worldId) return;
      const choice = picker.choice;
      const params = new URLSearchParams({ kind: choice.kind, count: String(NAME_BATCH), batch: String(choice.batch) });
      if (choice.gender && choice.kind === 'person') params.set('gender', choice.gender);
      if (choice.speakers.startsWith('tongue:')) params.set('tongue', choice.speakers.slice(7));
      if (choice.speakers.startsWith('realm:')) params.set('realm', choice.speakers.slice(6));
      [...bookCast(), ...picker.shown.map(row => row.name)].slice(0, 200).forEach(name => params.append('exclude', name));
      const sequence = ++picker.sequence;
      renderNameRows([], t('Drawing names…'));
      const result = await api(`/api/worlds/${encodeURIComponent(view.worldId)}/name-forge?${params}`);
      if (sequence !== picker.sequence || !picker.node) return;
      if (!result.ok) { renderNameRows([], result.body?.error || t('No names could be drawn.')); return; }
      if (!picker.catalog && result.body.catalog) {
        picker.catalog = result.body.catalog;
        const speakers = picker.node.querySelector('[data-name-speakers]');
        if (speakers) speakers.innerHTML = speakersOptions(picker.catalog, choice.speakers);
      }
      picker.rows = result.body.names || [];
      picker.shown.push(...picker.rows);
      renderNameRows(picker.rows);
    }

    /* Open the picker at (x, y). `wanted` names the character's tongue,
       realm or culture; `actions` are [label, act(name, row)] pairs, the
       first run by a click on the name itself. */
    async function openNamePicker({ x = 0, y = 0, kind = 'person', wanted = {}, actions = [], title = '' } = {}) {
      closeNamePicker();
      const doc = deps.document;
      if (!doc || !view.worldId || !actions.length) return null;
      picker.back = doc.activeElement;
      picker.actions = actions;
      picker.shown = [];
      // A character's pronouns choose the form of the names offered.
      picker.choice = { kind, batch: 0, speakers: '', gender: NAME_FORMS.some(([id]) => id && id === wanted.gender) ? wanted.gender : '' };
      const node = doc.createElement('div');
      node.className = 'ms-name-picker';
      node.setAttribute('role', 'dialog');
      node.setAttribute('aria-label', t('Suggest a name'));
      node.innerHTML = `<div class="ms-name-head"><strong>${escapeHtml(title || t('Suggest a name'))}</strong>
          <button type="button" class="icon-btn" data-panel-close data-name-close aria-label="${escapeHtml(t('Close name suggestions'))}">×</button></div>
        <div class="ms-name-choices">
          <label><span>${escapeHtml(t('Kind'))}</span><select data-name-kind>${NAME_KINDS.map(([id, label]) => `<option value="${id}"${id === kind ? ' selected' : ''}>${escapeHtml(t(label))}</option>`).join('')}</select></label>
          <label><span>${escapeHtml(t('Spoken by'))}</span><select data-name-speakers>${speakersOptions(null, '')}</select></label>
          <label data-name-gender-field${kind === 'person' ? '' : ' class="hidden"'}><span>${escapeHtml(t('Form'))}</span><select data-name-gender>${NAME_FORMS.map(([id, label]) => `<option value="${id}"${id === picker.choice.gender ? ' selected' : ''}>${escapeHtml(t(label))}</option>`).join('')}</select></label>
        </div>
        <ul class="ms-name-list" aria-live="polite"></ul>
        <div class="ms-name-foot"><button type="button" class="btn btn-ghost btn-sm" data-name-more>${escapeHtml(t('More names'))}</button>
          <small>${escapeHtml(t('Never a name the world or this book already holds.'))}</small></div>`;
      node.style.position = 'fixed';
      doc.body.append(node);
      picker.node = node;
      const box = node.getBoundingClientRect();
      const width = doc.documentElement.clientWidth || 0;
      const height = doc.documentElement.clientHeight || 0;
      node.style.left = `${Math.max(4, Math.min(x, width - box.width - 4))}px`;
      node.style.top = `${Math.max(4, Math.min(y, height - box.height - 4))}px`;
      node.addEventListener('click', event => {
        if (event.target.closest('[data-name-close]')) { closeNamePicker(); return; }
        if (event.target.closest('[data-name-more]')) { picker.choice.batch += 1; drawNames(); return; }
        const pick = event.target.closest('[data-name-pick]');
        const action = event.target.closest('[data-name-action]');
        const index = Number((pick || action)?.dataset.namePick ?? action?.dataset.nameRow);
        const row = picker.rows?.[index];
        if (!row) return;
        const [, act] = picker.actions[action ? Number(action.dataset.nameAction) : 0] || [];
        closeNamePicker();
        act?.(row.name, row);
      });
      node.addEventListener('change', event => {
        if (event.target.matches('[data-name-kind]')) {
          picker.choice.kind = event.target.value;
          node.querySelector('[data-name-gender-field]')?.classList.toggle('hidden', picker.choice.kind !== 'person');
        }
        if (event.target.matches('[data-name-speakers]')) picker.choice.speakers = event.target.value;
        if (event.target.matches('[data-name-gender]')) picker.choice.gender = event.target.value;
        picker.choice.batch = 0;
        drawNames();
      });
      node.addEventListener('keydown', event => {
        if (event.key === 'Escape') { event.preventDefault(); closeNamePicker(); }
      });
      doc.addEventListener('mousedown', dismissNamePicker, true);
      // The first batch tells the picker which tongues and realms there are;
      // a character's own speakers are chosen from them and drawn again.
      await drawNames();
      const speakers = speakersFor(picker.catalog, wanted);
      if (picker.node === node && speakers) {
        picker.choice.speakers = speakers;
        const select = node.querySelector('[data-name-speakers]');
        if (select) select.value = speakers;
        await drawNames();
      }
      if (picker.node === node) node.querySelector('[data-name-pick]')?.focus?.();
      return node;
    }

    /* Suggest a name on a character's page: names their people would give,
       each copied, or made a character page of its own. */
    function suggestFromPage(button) {
      const dossier = view.sideDossier;
      const wanted = dossier?.naming || {};
      const at = button?.getBoundingClientRect?.() || { left: 0, bottom: 0 };
      return openNamePicker({ x: at.left, y: at.bottom + 4, kind: 'person', wanted,
        title: t('Names {name}’s people would give', { name: dossier?.name || '' }),
        actions: [
          [t('Copy'), async name => {
            try {
              if (typeof copyText !== 'function') throw new Error(t('No clipboard'));
              await copyText(name);
              announceInteraction('completed', t('Name copied'), t('{name} is on the clipboard.', { name }));
            } catch (error) {
              announceInteraction('failed', t('Name not copied'), error.message || t('The clipboard is not available.'));
            }
          }],
          [t('Add as character'), (name, row) => {
            const tongue = picker.catalog && speakersFor(picker.catalog, wanted).startsWith('tongue:')
              ? speakersFor(picker.catalog, wanted).slice(7) : '';
            const pronouns = FORM_PRONOUNS[row?.form];
            return hub.createCharacter(name, { ...(tongue ? { tongue } : {}), ...(pronouns ? { pronouns } : {}) }).then(made => {
              if (made) openGazetteerEntry(`characters:${made.id}`);
            });
          }],
        ] });
    }

    /* --- Paths through the book (world/manuscript/book_paths.py) -----------
       Each character's places in story order over the world's relief, one
       colour each, numbered by chapter, flashbacks hollow and dashed, with
       a soft heat of where the book happens. Replay walks the book scene by
       scene; the figure is saved into the world and placed in the chapter. */
    const pathsState = { dialog: null, data: null, chosen: null, step: 0, timer: null };
    const pathsT = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
      ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
    const xy = stop => [((Number(stop.lon) + 180) / 360 * 1000).toFixed(1), ((90 - Number(stop.lat)) / 180 * 500).toFixed(1)];

    function pathsDialog() {
      if (pathsState.dialog?.isConnected) return pathsState.dialog;
      const doc = globalThis.document;
      const dialog = doc.createElement('dialog');
      dialog.id = 'book-paths';
      dialog.className = 'society-dialog book-paths-dialog';
      dialog.setAttribute('aria-labelledby', 'book-paths-title');
      dialog.innerHTML = `<div class="modal-head"><div><span class="eyebrow" data-i18n="Manuscript">${escapeHtml(pathsT('Manuscript'))}</span>
        <h2 id="book-paths-title" data-i18n="Paths through the book">${escapeHtml(pathsT('Paths through the book'))}</h2></div>
        <button type="button" class="close-modal" data-panel-close aria-label="${escapeHtml(pathsT('Close paths through the book'))}" data-i18n-attrs="aria-label">&times;</button></div>
        <div class="modal-body society-body">
          <fieldset class="book-paths-people"><legend data-i18n="Characters">${escapeHtml(pathsT('Characters'))}</legend><div id="book-paths-people"></div></fieldset>
          <svg id="book-paths-map" class="book-paths-map" viewBox="0 0 1000 500" role="img" aria-label="${escapeHtml(pathsT('Paths through the book'))}" data-i18n-attrs="aria-label"></svg>
          <div class="book-paths-replay">
            <button type="button" class="btn btn-ghost btn-sm" data-book-paths-play data-i18n="Replay">${escapeHtml(pathsT('Replay'))}</button>
            <input id="book-paths-step" type="range" min="0" max="0" step="1" value="0" aria-label="${escapeHtml(pathsT('Scene in the replay'))}" data-i18n-attrs="aria-label">
            <span id="book-paths-caption" role="status" aria-live="polite"></span>
          </div>
        </div>
        <div class="modal-foot society-actions">
          <button type="button" class="btn btn-primary btn-sm" data-book-paths-figure data-i18n="Place as a figure in the chapter">${escapeHtml(pathsT('Place as a figure in the chapter'))}</button>
          <p id="book-paths-status" role="status" aria-live="polite"></p></div>`;
      (doc.getElementById('app') || doc.body).append(dialog);
      dialog.querySelector('[data-panel-close]').addEventListener('click', () => dialog.close());
      dialog.addEventListener('close', stopReplay);
      dialog.addEventListener('change', event => {
        if (event.target.matches?.('[data-book-paths-person]')) {
          pathsState.chosen = [...dialog.querySelectorAll('[data-book-paths-person]:checked')].map(box => box.value);
          loadPaths();
        }
      });
      dialog.addEventListener('input', event => {
        if (event.target.id === 'book-paths-step') { stopReplay(); drawPaths(Number(event.target.value)); }
      });
      dialog.addEventListener('click', event => {
        if (event.target.closest?.('[data-book-paths-play]')) togglePlay();
        if (event.target.closest?.('[data-book-paths-figure]')) placePathsFigure();
      });
      pathsState.dialog = dialog;
      return dialog;
    }

    function pathsStatus(text) {
      const box = pathsState.dialog?.querySelector('#book-paths-status');
      if (box) box.textContent = text;
    }

    function pathsQuery() {
      return { book: view.bookId, ...(pathsState.chosen?.length ? { characters: pathsState.chosen.join(',') } : {}) };
    }

    /* The whole book when ``upTo`` is past its last scene; otherwise only
       what has happened by that scene, with each traveller where they are. */
    function drawPaths(upTo = Infinity) {
      const data = pathsState.data;
      const svg = pathsState.dialog?.querySelector('#book-paths-map');
      if (!svg || !data) return;
      const world = encodeURIComponent(view.worldId);
      const most = Math.max(1, ...data.places.map(place => place.scenes));
      const heat = data.places.map(place => {
        const [x, y] = xy(place);
        return `<circle class="book-paths-heat" cx="${x}" cy="${y}" r="${(4 + 14 * Math.sqrt(place.scenes / most)).toFixed(1)}"><title>${escapeHtml(pathsT('{place}: {count} scenes', { place: place.name, count: place.scenes }))}</title></circle>`;
      }).join('');
      const lines = data.paths.map(path => {
        const shown = path.stops.filter(stop => stop.order <= upTo);
        if (!shown.length) return '';
        const legs = shown.slice(1).map((stop, index) => {
          const [x1, y1] = xy(shown[index]);
          const [x2, y2] = xy(stop);
          return `<line x1="${x1}" y1="${y1}" x2="${x2}" y2="${y2}" stroke="${path.colour}" class="${stop.flashback || shown[index].flashback ? 'is-flashback' : ''}"/>`;
        }).join('');
        const marks = shown.map(stop => {
          const [x, y] = xy(stop);
          return `<g class="book-paths-stop${stop.flashback ? ' is-flashback' : ''}"><circle cx="${x}" cy="${y}" r="4" stroke="${path.colour}" fill="${stop.flashback ? 'white' : path.colour}"/>
            <text x="${Number(x) + 5}" y="${Number(y) - 5}" fill="${path.colour}">${stop.chapters[0]}</text>
            <title>${escapeHtml(pathsT('{name} in {place}, chapter {chapter}', { name: path.name, place: stop.name, chapter: stop.chapters.join(', ') }))}</title></g>`;
        }).join('');
        return `<g class="book-paths-line">${legs}${marks}</g>`;
      }).join('');
      svg.innerHTML = `<image href="/api/worlds/${world}/file/01_relief.png?projection=equirectangular&caption=0" x="0" y="0" width="1000" height="500" preserveAspectRatio="none"/>${heat}${lines}`;
      const caption = pathsState.dialog.querySelector('#book-paths-caption');
      const stops = data.paths.flatMap(path => path.stops.map(stop => ({ ...stop, who: path.name })));
      const now = stops.filter(stop => stop.order <= upTo).sort((a, b) => b.order - a.order)[0];
      if (caption) {
        caption.textContent = Number.isFinite(upTo) && now
          ? pathsT('Chapter {chapter}: {name} in {place}', { chapter: now.chapter, name: now.who, place: now.name })
          : pathsT('{count} located scenes', { count: data.located_scenes });
      }
    }

    function renderPeople() {
      const box = pathsState.dialog?.querySelector('#book-paths-people');
      const data = pathsState.data;
      if (!box || !data) return;
      const drawn = new Map(data.paths.map(path => [path.name, path.colour]));
      box.innerHTML = data.characters.length ? data.characters.map(row => `<label class="book-paths-person">
        <input type="checkbox" data-book-paths-person value="${escapeHtml(row.name)}" ${drawn.has(row.name) ? 'checked' : ''}>
        <span class="book-paths-swatch" style="background:${drawn.get(row.name) || 'transparent'}"></span>${escapeHtml(row.name)}
        <span class="side-note">${escapeHtml(pathsT('{count} scenes', { count: row.scenes }))}</span></label>`).join('')
        : `<p>${escapeHtml(pathsT('Set each scene’s Place and its point of view or characters in the Plan tab, and the paths appear here.'))}</p>`;
      const slider = pathsState.dialog.querySelector('#book-paths-step');
      if (slider) {
        slider.max = String(Math.max(0, data.located_scenes - 1));
        slider.value = slider.max;
      }
    }

    async function loadPaths() {
      if (!view.worldId || !view.bookId) return;
      stopReplay();
      pathsStatus(pathsT('Reading the book…'));
      const result = await api(hub.manuscriptUrl(view.worldId, '/book-paths', pathsQuery()));
      if (!result.ok) { pathsStatus(result.body?.error || pathsT('The paths could not be read')); return; }
      pathsState.data = result.body;
      renderPeople();
      drawPaths();
      pathsStatus('');
    }

    function stopReplay() {
      if (pathsState.timer) clearInterval(pathsState.timer);
      pathsState.timer = null;
      const play = pathsState.dialog?.querySelector('[data-book-paths-play]');
      if (play) play.textContent = pathsT('Replay');
    }

    function togglePlay() {
      if (pathsState.timer) { stopReplay(); return; }
      const slider = pathsState.dialog?.querySelector('#book-paths-step');
      const last = Math.max(0, (pathsState.data?.located_scenes || 1) - 1);
      if (!slider || !pathsState.data) return;
      let step = Number(slider.value) >= last ? 0 : Number(slider.value);
      drawPaths(step);
      slider.value = String(step);
      pathsState.dialog.querySelector('[data-book-paths-play]').textContent = pathsT('Pause');
      pathsState.timer = setInterval(() => {
        step += 1;
        slider.value = String(step);
        drawPaths(step);
        if (step >= last) stopReplay();
      }, 700);
    }

    async function placePathsFigure() {
      pathsStatus(pathsT('Drawing…'));
      const result = await api(hub.manuscriptUrl(view.worldId, '/book-paths/figure', pathsQuery()));
      if (!result.ok) { pathsStatus(result.body?.error || pathsT('The paths could not be read')); return; }
      if (view.chapter) {
        insertFigure(result.body.path, result.body.caption);
        pathsStatus(pathsT('Placed in the chapter.'));
      } else {
        pathsStatus(pathsT('Saved under {path}.', { path: result.body.path }));
      }
    }

    function openBookPaths() {
      if (!view.worldId || !view.bookId) return;
      const dialog = pathsDialog();
      if (!dialog.open) dialog.showModal?.();
      pathsState.chosen = null;
      loadPaths();
    }

    function bind() {
      listen(deps.document, 'cartovox:dossier-saved', event => {
        if (event.detail.worldId === view.worldId && event.detail.id === view.sideDossier?.id)
          openGazetteerEntry(event.detail.id, {focus: false});
      });
      // The world calendar changed (web/world-calendar.js, FK-12): the open
      // dossier's Chronicle years are written in it, so it is read again; the
      // vault page beside it stays as it is.
      listen(deps.window || globalThis, 'cartovox:world-calendar-changed', async () => {
        const id = view.sideDossier?.id;
        const worldId = view.worldId;
        if (!id || !worldId) return;
        const turn = sideSequence;
        let result;
        try { result = await api(gazetteerUrl(worldId, '/entry', { id })); } catch (error) { return; }
        if (turn !== sideSequence || view.worldId !== worldId || view.sideDossier?.id !== id) return;
        if (!result.ok || !Array.isArray(result.body?.sections)) return;
        view.sideDossier = result.body;
        renderSide();
      });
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
        if (event?.target?.closest?.('[data-book-paths]')) { openBookPaths(); return; }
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
        // "Say it in…" on a tongue's page: its script goes into the chapter.
        const say = event?.target?.closest?.('[data-tongue-say-go]');
        if (say && !say.disabled) {
          getGazetteerKit()?.sayInTongue?.({ worldId: view.worldId, ringId: view.sideDossier?.ring_id, button: say, escapeHtml,
            insert: view.chapter ? (path, caption) => insertFigure(path, caption) : null });
          return;
        }
        const character = event?.target?.closest?.('[data-add-character]');
        if (character && !character.disabled) {
          const tongue = character.dataset.characterTongue || '';
          const name = character.dataset.addCharacter;
          // The button says it is working; on success the dossier replaces it.
          const pronouns = character.dataset.characterPronouns || '';
          trackWork(() => hub.createCharacter(name, { ...(tongue ? { tongue } : {}), ...(pronouns ? { pronouns } : {}) }), {
            control: character, working: t('Making the page…'),
            notice: { title: t('Still making a page for {name}', { name }),
                      detail: t('The character page is being written into the world’s Compendium.') },
          }).then(made => { if (made) openGazetteerEntry(`characters:${made.id}`); });
        }
      });
      listen(el(ids.sideBrief), 'click', () => { copyBrief(); });
      listen(el('manuscript-side-names'), 'click', event => { suggestFromPage(event?.currentTarget || el('manuscript-side-names')); });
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
      copyBrief, pinBriefToNotes, showDossierOnMap, renderWorld, openNamePicker, closeNamePicker,
      openBookPaths, bindWorld: bind,
    };
    Object.assign(hub, world);
    return world;
  }

  return Object.freeze({ create, searchWorld, gazetteerIdFor });
}));
