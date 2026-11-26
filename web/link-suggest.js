/* [[ links in every lore field.

   The Manuscript suggests a page as soon as an author types "[[", and the
   Compendium turns a [[Name]] into a link wherever it renders lore. The
   lore fields themselves -- a faith's doctrine, a people's customs, a
   Chronicle event, an author note -- are plain boxes, so a link there had to
   be typed from memory, spelling and all. This offers the world's names
   under any of those boxes once "[[" is typed, and finishes the link on
   Enter, Tab or a click. Plain text stays plain text: nothing is inserted
   unless the author picks a name. */
(function attachAtlasLinkSuggest(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasLinkSuggest = api;
  if (root?.document && typeof module === 'undefined') {
    const start = () => api.install(root.document);
    if (root.document.readyState === 'loading') root.document.addEventListener('DOMContentLoaded', start, { once: true });
    else start();
  }
}(typeof globalThis !== 'undefined' ? globalThis : this, function linkSuggestModule() {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  /* An open link just before the caret: "[[" and what has been typed since. */
  const QUERY_RE = /\[\[([^[\]\n|]{0,60})$/;
  const LIMIT = 8;
  const MAJOR = new Set(['realm', 'people', 'faith']);
  /* The lore boxes that take links. */
  const FIELDS = [
    '[data-describe-field]', '#le-note-text', '#le-event-text', '#le-hook-synopsis',
    '#chronicle-event-description', '#chronicle-era-summary', '[data-lore-link-input]',
  ].join(', ');
  const KIND_LABELS = Object.freeze({
    cities: 'settlement', realms: 'realm', cultures: 'people', rivers: 'river',
    lakes: 'lake', ranges: 'range', peaks: 'peak', deserts: 'desert', waters: 'sea',
    continents: 'continent', oceans: 'ocean', powers: 'place of power', regions: 'region',
    religions: 'faith', sky: 'constellation',
  });

  /** What is being linked, when the caret sits inside an unfinished [[. */
  function query(text, caret) {
    const match = QUERY_RE.exec(String(text || '').slice(0, caret));
    return match ? match[1] : null;
  }

  /** The names that answer a query: whole-name starts first, then a word
      start, then anywhere; shorter names first within each. */
  function matches(names, typed, limit = LIMIT) {
    const needle = String(typed || '').trim().toLocaleLowerCase();
    const scored = [];
    for (const row of names || []) {
      const name = String(row?.name || '');
      const lower = name.toLocaleLowerCase();
      let score = 3;
      if (!needle || lower.startsWith(needle)) score = 0;
      else if (lower.split(/[\s'’-]+/).some(word => word.startsWith(needle))) score = 1;
      else if (lower.includes(needle)) score = 2;
      if (score < 3) scored.push({ ...row, score });
    }
    // Realms, peoples and faiths before the hundreds of towns.
    const rank = row => (MAJOR.has(row.kind) ? 0 : row.kind === 'settlement' ? 2 : 1);
    scored.sort((a, b) => a.score - b.score || rank(a) - rank(b)
      || a.name.length - b.name.length || a.name.localeCompare(b.name));
    return scored.slice(0, limit);
  }

  /** The text with the open link finished as [[name]], and where the caret
      goes: after it. A "]]" already typed after the caret is reused. */
  function complete(text, caret, name) {
    const value = String(text || '');
    const before = value.slice(0, caret).replace(QUERY_RE, `[[${name}]]`);
    const after = value.slice(caret).replace(/^\]\]/, '');
    return { value: before + after, caret: before.length };
  }

  /** Every name in a world payload, once: the name registry (what the
      Compendium links to) and the lore's realms and peoples. */
  function worldNames(world) {
    const seen = new Set();
    const out = [];
    const add = (name, kind) => {
      const text = String(name || '').trim();
      const key = text.toLocaleLowerCase();
      if (!text || seen.has(key)) return;
      seen.add(key);
      out.push({ name: text, kind: KIND_LABELS[kind] || '' });
    };
    const registry = world?.summary?.name_registry || world?.name_registry || {};
    for (const record of registry.records || []) add(record.canonical || record.generated, record.type);
    for (const realm of world?.lore?.realms || []) add(realm.name, 'realms');
    for (const culture of world?.lore?.cultures || []) add(culture.name, 'cultures');
    for (const faith of world?.lore?.religions || []) {
      if (!/^Faith question for /.test(String(faith?.name || ''))) add(faith?.name, 'religions');
    }
    for (const [slug, body] of Object.entries(world?.lore?.author_notes || {})) {
      const heading = /^\s*#{1,6}\s+([^\n]+)/.exec(String(body || ''));
      const title = heading ? heading[1].trim() : String(slug).replace(/[_-]+/g, ' ').trim();
      if (title) add(title, 'lore');
    }
    return out;
  }

  function install(doc, options = {}) {
    if (!doc?.addEventListener || doc.__atlasLinkSuggest) return doc?.__atlasLinkSuggest || null;
    const names = options.names || (() => {
      // The app's state is a global of the page, not of this module.
      const held = typeof state !== 'undefined' ? state : globalThis.state; // eslint-disable-line no-undef
      return worldNames(held?.activeWorldData);
    });
    let list = null;
    let field = null;
    let rows = [];
    let active = 0;
    let cache = { world: null, rows: [] };

    /* The constellations (world/sky_lore.py) are not in the world payload:
       they are read once a world from its gazetteer, and offered from then on. */
    let sky = { world: null, rows: [] };
    function skyNames(world) {
      const held = typeof state !== 'undefined' ? state : globalThis.state; // eslint-disable-line no-undef
      const worldId = held?.activeWorldId;
      if (options.names || !worldId || typeof globalThis.fetch !== 'function') return [];
      if (sky.world === world) return sky.rows;
      sky = { world, rows: [] };
      const asked = sky;
      globalThis.fetch(`/api/worlds/${encodeURIComponent(worldId)}/gazetteer?kind=sky&limit=100`)
        .then(response => (response.ok ? response.json() : null))
        .then(body => {
          if (sky !== asked || !Array.isArray(body?.entries)) return;
          asked.rows = body.entries.filter(row => row.id !== 'sky:overview')
            .map(row => ({ name: String(row.name || ''), kind: KIND_LABELS.sky }))
            .filter(row => row.name);
          cache = { world: null, rows: [] };
        })
        .catch(() => {});
      return sky.rows;
    }

    function namesNow() {
      const world = (typeof state !== 'undefined' ? state : globalThis.state)?.activeWorldData || null; // eslint-disable-line no-undef
      if (options.names || cache.world !== world) {
        const known = names();
        const seen = new Set(known.map(row => row.name.toLocaleLowerCase()));
        cache = { world, rows: [...known, ...skyNames(world).filter(row => !seen.has(row.name.toLocaleLowerCase()))] };
      }
      return cache.rows;
    }

    function ensureList() {
      if (list) return list;
      list = doc.createElement('ul');
      list.id = 'link-suggest-list';
      list.className = 'link-suggest';
      list.setAttribute('role', 'listbox');
      list.setAttribute('aria-label', t('Names to link'));
      list.dataset.i18nAttrs = 'aria-label';
      list.hidden = true;
      // A press on a name must not take focus from the box first.
      list.addEventListener('mousedown', event => event.preventDefault());
      list.addEventListener('click', event => {
        const item = event.target?.closest?.('[data-link-index]');
        if (item) accept(Number(item.dataset.linkIndex));
      });
      doc.body.appendChild(list);
      return list;
    }

    function close() {
      if (list) list.hidden = true;
      if (field) {
        field.removeAttribute('aria-activedescendant');
        field.setAttribute('aria-expanded', 'false');
      }
      rows = [];
    }

    function show(target, found) {
      const box = ensureList();
      field = target;
      rows = found;
      active = Math.min(active, rows.length - 1);
      box.replaceChildren(...rows.map((row, index) => {
        const item = doc.createElement('li');
        item.id = `link-suggest-${index}`;
        item.setAttribute('role', 'option');
        item.dataset.linkIndex = String(index);
        item.setAttribute('aria-selected', String(index === active));
        const name = doc.createElement('span');
        name.textContent = row.name;
        item.append(name);
        if (row.kind) {
          const kind = doc.createElement('small');
          kind.textContent = globalThis.AtlasInterfaceLanguage?.t?.(row.kind) || row.kind;
          item.append(kind);
        }
        return item;
      }));
      const rect = target.getBoundingClientRect();
      box.style.left = `${Math.round(rect.left)}px`;
      box.style.top = `${Math.round(rect.bottom + 2)}px`;
      box.style.minWidth = `${Math.round(Math.min(rect.width, 360))}px`;
      box.hidden = false;
      target.setAttribute('aria-autocomplete', 'list');
      target.setAttribute('aria-controls', box.id);
      target.setAttribute('aria-expanded', 'true');
      target.setAttribute('aria-activedescendant', `link-suggest-${active}`);
    }

    function accept(index) {
      const row = rows[index];
      const target = field;
      if (!row || !target) return;
      const done = complete(target.value, target.selectionStart ?? target.value.length, row.name);
      target.value = done.value;
      target.setSelectionRange?.(done.caret, done.caret);
      close();
      target.focus();
      // The box's owner hears the change as it hears typing.
      target.dispatchEvent(new (doc.defaultView?.Event || Event)('input', { bubbles: true }));
    }

    function onInput(event) {
      const target = event.target;
      if (!target?.matches?.(FIELDS)) return;
      const typed = query(target.value, target.selectionStart ?? target.value.length);
      if (typed === null) { if (field === target) close(); return; }
      const found = matches(namesNow(), typed);
      if (!found.length) { close(); return; }
      if (field !== target || !rows.length) active = 0;
      show(target, found);
    }

    function onKeydown(event) {
      if (!rows.length || event.target !== field || list?.hidden) return;
      if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
        event.preventDefault();
        active = (active + (event.key === 'ArrowDown' ? 1 : rows.length - 1)) % rows.length;
        show(field, rows);
      } else if (event.key === 'Enter' || event.key === 'Tab') {
        event.preventDefault();
        accept(active);
      } else if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        close();
      }
    }

    function onBlur(event) {
      if (event.target === field) close();
    }

    doc.addEventListener('input', onInput, true);
    doc.addEventListener('keydown', onKeydown, true);
    doc.addEventListener('focusout', onBlur, true);
    // The list is placed under the box once; a scroll moves the box away.
    const onScroll = () => { if (rows.length) close(); };
    doc.addEventListener('scroll', onScroll, true);
    const controller = Object.freeze({
      close,
      dispose() {
        doc.removeEventListener('input', onInput, true);
        doc.removeEventListener('keydown', onKeydown, true);
        doc.removeEventListener('focusout', onBlur, true);
        doc.removeEventListener('scroll', onScroll, true);
        list?.remove();
        delete doc.__atlasLinkSuggest;
      },
    });
    doc.__atlasLinkSuggest = controller;
    return controller;
  }

  return { query, matches, complete, worldNames, install, FIELDS, KIND_LABELS };
}));
