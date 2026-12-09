/* The reader's companion (world/reader_packet.py): the author picks the
   realms, places, peoples and characters to give readers, and the map, a
   guide to the names and the history; the server writes the pages. */
(function attachAtlasReaderPacket(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasReaderPacket = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function readerPacketModule() {
  'use strict';
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  /* The parts as they are named inside a sentence. */
  const PART_WORDS = {map: 'the map', glossary: 'saying the names', timeline: 'the history, as the chronicle dates it',
    distances: 'distances and days between towns'};

  const GROUPS = [['realms', 'Realms'], ['cultures', 'Peoples'], ['characters', 'People'], ['cities', 'Settlements'],
    ['lands', 'Lands'], ['ranges', 'Mountains'], ['rivers', 'Rivers'], ['lakes', 'Lakes'], ['waters', 'Seas'],
    ['oceans', 'Oceans'], ['deserts', 'Deserts'], ['continents', 'Continents'], ['powers', 'Places of power']];
  // Distances: a chart for each chosen realm, or between the capitals (world/reader_packet.py).
  const PARTS = [['map', 'The map'], ['glossary', 'Saying the names'], ['timeline', 'The history, as the Chronicle dates it'],
    ['distances', 'Distances and days between towns']];

  /* What a companion starts with: every realm, people and character, and
     the capitals. */
  function defaults(entries) {
    return new Set(entries.filter(row => ['realms', 'cultures', 'characters'].includes(row.kind)
      || (row.kind === 'cities' && /^Capital/.test(String(row.subtitle || '')))).map(row => row.id));
  }

  /* The pages the Find box shows, in the order the groups list them:
     Shift-click and Select all work on this order, not the raw index. */
  function shown(entries, filter) {
    const words = String(filter || '').trim().toLowerCase();
    return GROUPS.flatMap(([kind]) => entries.filter(row => row.kind === kind
      && (!words || String(row.name).toLowerCase().includes(words))));
  }

  /* Every shown id from one page to another, inclusive, whichever way the
     author Shift-clicked. An anchor the filter hid falls back to the page
     clicked, so a range always chooses at least the page under the click. */
  function between(rows, anchorId, targetId) {
    const start = rows.findIndex(row => row.id === anchorId);
    const end = rows.findIndex(row => row.id === targetId);
    if (end < 0) return [];
    if (start < 0) return [targetId];
    return rows.slice(Math.min(start, end), Math.max(start, end) + 1).map(row => row.id);
  }

  /* The chosen set after marking or clearing several pages at once. */
  function withChosen(chosen, ids, checked) {
    const next = new Set(chosen);
    for (const id of ids) { if (checked) next.add(id); else next.delete(id); }
    return next;
  }

  function query(chosen, parts, title) {
    const params = new URLSearchParams();
    params.set('entries', [...chosen].join(','));
    params.set('parts', [...parts].join(','));
    if (title) params.set('title', title);
    return params.toString();
  }

  function create(context) {
    const {document: doc, state, escapeHtml, host} = context;
    const request = context.fetch;
    let entries = null, loadedFor = null, chosen = new Set(), parts = new Set(PARTS.map(([id]) => id));
    let filter = '', title = '', status = '', anchorId = null;
    const trackWork = (task, options) => Helpers.trackWork(task, options, doc);

    async function load() {
      const world = state.activeWorldId;
      const response = await request(`/api/worlds/${encodeURIComponent(world)}/gazetteer`);
      const body = await response.json();
      if (state.activeWorldId !== world) return;
      entries = response.ok ? (body.entries || []).filter(row => GROUPS.some(([kind]) => kind === row.kind)) : [];
      chosen = defaults(entries);
      anchorId = null;
      loadedFor = world;
      render();
    }

    async function download() {
      const world = state.activeWorldId;
      status = t('Writing the companion…');
      render();
      try {
        // The status line says what is happening; the button says it is
        // still happening, and holds against a second press.
        const response = await trackWork(
          () => request(`/api/worlds/${encodeURIComponent(world)}/export/reader-packet?${query(chosen, parts, title)}`),
          { control: host()?.querySelector?.('#reader-download'),
            notice: { title: t('Still writing the companion'),
                      detail: t('Every chosen page is being written; the download starts when it finishes.') } });
        if (!response.ok) {
          const body = await response.json().catch(() => ({}));
          throw Error(body.error || t('The companion could not be written.'));
        }
        Helpers.saveBlob(await response.blob(),
          `${Helpers.safeFilename(title || 'Reader companion')}.zip`, { document: doc });
        const including = PARTS.filter(([id]) => parts.has(id)).map(([id]) => t(PART_WORDS[id])).join(', ');
        status = parts.size
          ? t(chosen.size === 1 ? 'Companion downloaded: 1 page with {parts}.' : 'Companion downloaded: {count} pages with {parts}.', {count: chosen.size, parts: including})
          : t(chosen.size === 1 ? 'Companion downloaded: 1 page.' : 'Companion downloaded: {count} pages.', {count: chosen.size});
      } catch (error) { status = error.message; }
      render();
    }

    async function downloadReader() {
      const world = state.activeWorldId;
      if (!world) return;
      try {
        const response = await trackWork(() => request(`/api/worlds/${encodeURIComponent(world)}/export/free-reader`),
          { control: host()?.querySelector?.('#reader-download-free') });
        if (!response.ok) throw Error(t('The reader could not be prepared.'));
        Helpers.saveBlob(await response.blob(), 'CartoVox-Reader.html', { document: doc });
        if (world === state.activeWorldId) { status = t('Offline reader downloaded. Open it in a browser, then choose a world backup or packet.'); render(); }
      } catch (error) { if (world === state.activeWorldId) { status = error.message; render(); } }
    }

    function render() {
      const target = host();
      if (!target) return;
      if (!state.activeWorldId) { target.innerHTML = '<p class="side-note" data-i18n="Open a world to make a companion for its readers.">Open a world to make a companion for its readers.</p>'; return; }
      if (loadedFor !== state.activeWorldId || !entries) {
        target.innerHTML = '<p class="side-note" data-i18n="Reading the world’s places and people…">Reading the world’s places and people…</p>';
        if (loadedFor !== state.activeWorldId) { loadedFor = state.activeWorldId; load(); }
        return;
      }
      const rows = shown(entries, filter);
      const groups = GROUPS.map(([kind, label]) => {
        const members = rows.filter(row => row.kind === kind);
        if (!members.length) return '';
        return `<fieldset class="reader-group"><legend>${escapeHtml(t(label))} <small>${escapeHtml(t('{count} of {total}', {count: members.filter(row => chosen.has(row.id)).length, total: members.length}))}</small></legend>
          ${members.slice(0, 300).map(row => `<label><input type="checkbox" data-reader-entry="${escapeHtml(row.id)}"${chosen.has(row.id) ? ' checked' : ''}> ${escapeHtml(row.name)}</label>`).join('')}</fieldset>`;
      }).join('');
      target.innerHTML = `
        <section class="reader-view" aria-label="Reader's companion" data-i18n-attrs="aria-label">
          <h2 data-i18n="A reader’s companion">A reader’s companion</h2>
          <p class="side-note" data-i18n="Dossier pages without story material, your notes or armies.">Dossier pages without story material, your notes or armies.</p>
          <label class="travel-field"><span data-i18n="Title">Title</span><input id="reader-title" maxlength="120" value="${escapeHtml(title)}" placeholder="A reader’s companion" data-i18n-attrs="placeholder"></label>
          <div class="reader-parts">${PARTS.map(([id, label]) => `<label><input type="checkbox" data-reader-part="${id}"${parts.has(id) ? ' checked' : ''}> ${escapeHtml(t(label))}</label>`).join('')}</div>
          <label class="travel-field"><span data-i18n="Find">Find</span><input id="reader-filter" value="${escapeHtml(filter)}" placeholder="a name" data-i18n-attrs="placeholder"></label>
          <div class="reader-selection">
            <p id="reader-count" class="reader-count" role="status" aria-live="polite">${escapeHtml(t('{count} of {total} chosen', {count: chosen.size, total: entries.length}))}</p>
            <div class="btn-row">
              <button type="button" id="reader-select-all" class="btn btn-ghost btn-sm">${escapeHtml(t('Select all'))}</button>
              <button type="button" id="reader-clear" class="btn btn-ghost btn-sm">${escapeHtml(t('Clear selection'))}</button>
            </div>
          </div>
          <p class="side-note reader-hint" data-i18n="Shift-click or Shift-Space chooses a range; Ctrl- or Cmd-click toggles one page.">Shift-click or Shift-Space chooses a range; Ctrl- or Cmd-click toggles one page.</p>
          <div class="reader-groups">${groups || '<p class="side-note" data-i18n="Nothing matches.">Nothing matches.</p>'}</div>
          <div class="btn-row"><button type="button" id="reader-download" class="btn btn-primary btn-sm"${chosen.size || parts.size ? '' : ' disabled'}>${escapeHtml(chosen.size === 1 ? t('Download the companion (1 page)') : t('Download the companion ({count} pages)', {count: chosen.size}))}</button></div>
          <p class="side-note" data-keep-note data-i18n="The ZIP includes a free offline reader. Extract CartoVox-Reader.html, open it in a browser, then choose the packet ZIP. Full world backups can contain private material.">The ZIP includes a free offline reader. Extract CartoVox-Reader.html, open it in a browser, then choose the packet ZIP. Full world backups can contain private material.</p>
          <button type="button" id="reader-download-free" class="btn btn-ghost btn-sm" data-i18n="Download free offline reader">Download free offline reader</button>
          <p id="reader-status" class="side-note" role="status">${escapeHtml(status)}</p>
        </section>`;
      target.querySelector('#reader-title').addEventListener('input', event => { title = event.target.value; });
      target.querySelector('#reader-filter').addEventListener('input', event => {
        filter = event.target.value;
        const at = event.target.selectionStart;
        render();
        const again = target.querySelector('#reader-filter');
        again?.focus();
        again?.setSelectionRange(at, at);
      });
      const focusEntry = id => {
        for (const box of target.querySelectorAll('[data-reader-entry]')) {
          if (box.dataset.readerEntry === id) { box.focus(); return; }
        }
      };
      /* A range (Shift-click, Shift-Space) takes the state of the page
         clicked, from the last page clicked to this one. */
      const chooseRange = (id, checked) => {
        chosen = withChosen(chosen, between(shown(entries, filter), anchorId, id), checked);
        anchorId = id;
        render();
        focusEntry(id);
      };
      target.querySelectorAll('[data-reader-entry]').forEach(box => {
        const id = box.dataset.readerEntry;
        box.addEventListener('click', event => {
          if (event.shiftKey) { event.preventDefault(); chooseRange(id, box.checked); return; }
          chosen = withChosen(chosen, [id], box.checked);
          anchorId = id;
          render();
          focusEntry(id);
        });
        box.addEventListener('keydown', event => {
          if (!event.shiftKey || (event.key !== ' ' && event.code !== 'Space')) return;
          event.preventDefault();
          chooseRange(id, !box.checked);
        });
        // The label is most of a row: Shift-clicking it is the same range.
        box.closest('label')?.addEventListener('click', event => {
          if (!event.shiftKey || event.target === box) return;
          event.preventDefault();
          chooseRange(id, !box.checked);
        });
      });
      target.querySelectorAll('[data-reader-part]').forEach(box => box.addEventListener('change', () => {
        if (box.checked) parts.add(box.dataset.readerPart); else parts.delete(box.dataset.readerPart);
        render();
      }));
      target.querySelector('#reader-select-all').addEventListener('click', () => {
        chosen = withChosen(chosen, shown(entries, filter).map(row => row.id), true);
        anchorId = null;
        render();
        target.querySelector('#reader-select-all')?.focus();
      });
      target.querySelector('#reader-clear').addEventListener('click', () => {
        chosen = new Set();
        anchorId = null;
        render();
        target.querySelector('#reader-clear')?.focus();
      });
      target.querySelector('#reader-download').addEventListener('click', download);
      target.querySelector('#reader-download-free').addEventListener('click', downloadReader);
    }

    return Object.freeze({render});
  }

  return {create, defaults, query, shown, between, withChosen, GROUPS, PARTS};
}));
