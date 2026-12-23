/* Your lore: everything the author imported or wrote, filed by category and
   by what it applies to (world/lore_scope.py).

   A tester imported lore "that covers nearly all land in the world" and
   found they could only pin it to one place on the map; it then appeared in
   no category and nowhere else in the Compendium. This page is where such lore
   lives now. Each entry says what it is (a phenomenon, a faith, a magic or
   law, an era, a faction...) and what it applies to (the whole world, some
   of the world's realms, provinces, peoples, regions or places, or a point on
   the map), and both can be changed here at any time. The Overview, the
   category pages of the Compendium, the gazetteer and the vault all read the same
   catalog.

   It also exports the applies-to control the import review uses, so the
   choice looks and behaves the same before and after an import. */
(function attachAtlasLoreCatalog(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasLoreCatalog = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function loreCatalogModule() {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

  /* The categories, in the order the page lists them. Mirrors
     CATEGORY_LABELS in world/lore_scope.py; the keys are the import review's
     record types. */
  const CATEGORIES = Object.freeze([
    ['phenomenon', 'Phenomenon', 'Phenomena'],
    ['magic', 'Magic or law', 'Magic and laws'],
    ['faith', 'Faith', 'Faiths'],
    ['faction', 'Faction', 'Factions'],
    ['era', 'Era of history', 'Eras of history'],
    ['event', 'Event', 'Events'],
    ['character', 'Character', 'Characters'],
    ['creature', 'Creature or species', 'Creatures and species'],
    ['place', 'Place', 'Places'],
    ['item', 'Item', 'Items'],
    ['note', 'Note', 'Notes'],
  ].map(row => Object.freeze(row)));
  const CATEGORY_LABELS = Object.freeze(Object.fromEntries(CATEGORIES.map(([id, label]) => [id, label])));

  /* The world's entries lore may apply to: mirrors SCOPE_KINDS. */
  const SCOPE_KINDS = Object.freeze(new Set([
    'realms', 'divisions', 'cultures', 'religions', 'tongues', 'continents',
    'lands', 'ranges', 'deserts', 'biomes', 'rivers', 'lakes', 'oceans',
    'waters', 'powers', 'cities',
  ]));
  const MAX_SCOPE_ENTRIES = 40;

  const SCOPE_MODES = Object.freeze([
    ['map', 'A point on the map, or not placed yet'],
    ['world', 'The whole world'],
    ['entries', 'Chosen regions, peoples and places'],
  ]);

  /** The scope as it is saved, from what the control holds. */
  function scopeValue(mode, entries) {
    if (mode === 'world') return { world: true };
    if (mode === 'entries') {
      const rows = (entries || []).filter(row => row && row.id)
        .map(row => ({ id: String(row.id), ...(row.name ? { name: String(row.name) } : {}) }));
      return rows.length ? { entries: rows } : null;
    }
    return null;
  }

  /** The control's mode and entries for a saved (or read) scope. */
  function scopeMode(scope) {
    if (scope?.world === true || scope?.kind === 'world') return 'world';
    if ((scope?.entries || []).length) return 'entries';
    return 'map';
  }

  /** Targets matching what the author typed: names first, then kinds. */
  function matchTargets(targets, query, chosen = [], limit = 12) {
    const needle = String(query || '').trim().toLowerCase();
    if (!needle) return [];
    const taken = new Set((chosen || []).map(row => row.id));
    const rows = [];
    for (const row of targets || []) {
      if (!SCOPE_KINDS.has(String(row.kind)) || taken.has(row.id)) continue;
      const name = String(row.name || '').toLowerCase();
      const score = name.startsWith(needle) ? 0 : name.includes(needle) ? 1
        : String(row.kind_label || '').toLowerCase().includes(needle) ? 2 : -1;
      if (score >= 0) rows.push([score, row]);
    }
    rows.sort((a, b) => a[0] - b[0] || String(a[1].name).localeCompare(String(b[1].name)));
    return rows.slice(0, limit).map(([, row]) => row);
  }

  /** A slug for a new written entry that no other note already has. */
  function slugFor(title, taken = {}) {
    const base = String(title || '').toLowerCase().normalize('NFKD')
      .replace(/[\u0300-\u036f]/g, '').replace(/[^a-z0-9]+/g, '-')
      .replace(/^-+|-+$/g, '').slice(0, 60) || 'lore';
    let slug = base;
    for (let n = 2; Object.prototype.hasOwnProperty.call(taken || {}, slug); n += 1) slug = `${base}-${n}`;
    return slug;
  }

  /** A note and its filing folded into the overrides document on the server,
      so saving one never erases the renames and notes beside it. */
  function withNote(overrides, slug, { text, category, scope, players, tags, parent, fields, structured } = {}) {
    const out = { ...(overrides || {}) };
    if (text !== undefined) out.notes = { ...(out.notes || {}), [slug]: text };
    const meta = { ...(out.note_meta || {}) };
    // What this save does not name (its tags, parent, fields, structured) stays as saved.
    const row = { ...(meta[slug] || {}) };
    delete row.category;
    delete row.scope;
    delete row.players;
    if (category && category !== 'note') row.category = category;
    if (scope) row.scope = scope;
    // Shared with the players (world/player_vault.py) until said otherwise.
    if (players ?? meta[slug]?.players === true) row.players = true;
    if (tags !== undefined) {
      if (tags.length) row.tags = [...tags];
      else delete row.tags;
    }
    // Its infobox (world/lore_templates.py KIND_FIELDS and the author's own).
    if (fields !== undefined) {
      const kept = Object.fromEntries(Object.entries(fields || {})
        .map(([key, value]) => [String(key).trim(), String(value ?? '').trim()]).filter(([key, value]) => key && value));
      if (Object.keys(kept).length) row.fields = kept;
      else delete row.fields;
    }
    // The page it sits under in the page tree (world/lore_scope.py), or none.
    if (parent !== undefined) {
      if (parent) row.parent = parent;
      else delete row.parent;
    }
    // Structured worldbuilding payload (magic_system, pantheon, faction_chart).
    if (structured !== undefined) {
      if (structured && typeof structured === 'object') row.structured = structured;
      else delete row.structured;
    }
    if (Object.keys(row).length) meta[slug] = row;
    else delete meta[slug];
    out.note_meta = meta;
    return out;
  }

  /** Tags as world/lore_scope.py clean_tags saves them: no "#", spaces made
      dashes, each once. Throws on a tag Obsidian would not read. */
  const MAX_TAGS = 24;
  const MAX_TAG = 40;
  function cleanTags(value) {
    const words = Array.isArray(value) ? value : String(value || '').split(/[,;\s]+/);
    const out = [];
    const seen = new Set();
    for (const raw of words) {
      const tag = String(raw || '').trim().replace(/^#+/, '').split(/\s+/).join('-')
        .replace(/[^\p{L}\p{N}_/-]+/gu, '').replace(/^[/-]+|[/-]+$/g, '');
      if (!tag || seen.has(tag.toLowerCase())) continue;
      if (tag.length > MAX_TAG) throw new Error(t('A tag is at most {count} characters', { count: MAX_TAG }));
      if (/^\d+$/.test(tag)) throw new Error(t('#{tag} needs a letter: a tag of numbers alone is no tag', { tag }));
      seen.add(tag.toLowerCase());
      out.push(tag);
    }
    if (out.length > MAX_TAGS) throw new Error(t('Use at most {count} tags on a page', { count: MAX_TAGS }));
    return out;
  }

  /** What a rebuild did to one place a page names, in the reader's words
      (world/lore_scope.py change_sentence says it the same way). */
  function changeSentence(change) {
    const was = change.was_name || '';
    const name = change.name || was;
    return (change.changes || []).map(kind => ({
      gone: () => t('{was} is not in the rebuilt world', { was }),
      renamed: () => t('{was} is now called {name}', { was, name }),
      moved: () => t('{name} moved {km} km', { name, km: change.km ?? '' }),
      owner: () => t('{name} now belongs to {owner}, not {was}', { name, owner: change.owner_now || '', was: change.owner_was || '' }),
    }[kind]?.() || '')).filter(Boolean).join('; ');
  }

  function sameTags(a, b) {
    return (a || []).join('\u0000').toLowerCase() === (b || []).join('\u0000').toLowerCase();
  }

  /* A DOM helper shared by both builders below. */
  function builder(doc) {
    return function element(tag, text, attrs = {}) {
      const node = doc.createElement(tag);
      if (text !== null && text !== undefined) node.textContent = text;
      for (const [key, value] of Object.entries(attrs)) {
        if (value !== undefined && value !== null && value !== false) node.setAttribute(key, value === true ? '' : value);
      }
      return node;
    };
  }

  /** The applies-to control: a choice of the whole world, some of its
      entries, or the map; for entries, a search over the world's own
      gazetteer and the chosen ones as removable chips. `onChange` gets the
      scope as it would be saved, or null. */
  function scopeControl(doc, { label = t('this lore'), scope = null, loadTargets = async () => [],
                               onChange = () => {}, disabled = false, idPrefix = 'lore-scope' } = {}) {
    const element = builder(doc);
    let mode = scopeMode(scope);
    let chosen = (scope?.entries || []).map(row => ({ id: row.id, name: row.name || row.id,
                                                     kind_label: row.kind_label || '' }));
    const box = element('fieldset', null, { class: 'lore-scope' });
    box.append(element('legend', t('Applies to')));
    const select = element('select', null, { 'aria-label': t('Applies to for {entry}', { entry: label }), id: `${idPrefix}-mode` });
    for (const [value, text] of SCOPE_MODES) select.append(element('option', t(text), { value }));
    select.value = mode;
    select.disabled = disabled;
    const entries = element('div', null, { class: 'lore-scope-entries' });
    const chips = element('div', null, { class: 'lore-scope-chips', 'aria-label': t('Chosen for {entry}', { entry: label }) });
    const search = element('input', null, {
      type: 'search', autocomplete: 'off', id: `${idPrefix}-search`,
      'aria-label': t('Find a region, people or place for {entry}', { entry: label }),
      placeholder: t('Find a realm, province, people, region, sea or city…'),
    });
    search.disabled = disabled;
    const results = element('ul', null, { class: 'lore-scope-results', role: 'list' });
    const note = element('p', null, { class: 'side-note lore-scope-note', role: 'status' });
    entries.append(chips, search, results, note);
    box.append(select, entries);
    let targets = null;

    function emit() { onChange(scopeValue(mode, chosen)); }

    function drawChips() {
      chips.replaceChildren();
      for (const row of chosen) {
        const chip = element('button', `${row.name} ×`, {
          type: 'button', class: 'ms-chip', 'data-scope-remove': row.id,
          'aria-label': t('Remove {name} from what {entry} applies to', { name: row.name, entry: label }),
        });
        chip.disabled = disabled;
        chip.addEventListener('click', () => {
          chosen = chosen.filter(item => item.id !== row.id);
          drawChips(); emit();
          // The chip is gone: the focus goes to the first one left, or to
          // the search box when none is.
          (chips.querySelector('button') || search).focus();
        });
        chips.append(chip);
      }
      note.textContent = chosen.length ? '' : t('Nothing chosen yet: search above and pick one or more.');
    }

    async function drawResults() {
      results.replaceChildren();
      if (!search.value.trim()) return;
      if (!targets) {
        note.textContent = t('Reading the world…');
        try { targets = await loadTargets(); } catch (_error) { targets = []; }
        note.textContent = '';
      }
      const rows = matchTargets(targets, search.value, chosen);
      if (!rows.length) {
        results.append(element('li', t('Nothing in the world is called “{name}”.', { name: search.value.trim() }), { class: 'side-note' }));
        return;
      }
      for (const row of rows) {
        const item = element('li', null);
        const pick = element('button', `${row.name} · ${row.kind_label || row.kind}`, {
          type: 'button', class: 'btn btn-ghost btn-sm', 'data-scope-add': row.id,
        });
        pick.disabled = disabled || chosen.length >= MAX_SCOPE_ENTRIES;
        pick.addEventListener('click', () => {
          chosen = [...chosen, { id: row.id, name: row.name, kind_label: row.kind_label }];
          search.value = '';
          results.replaceChildren();
          drawChips(); emit();
          search.focus();
        });
        item.append(pick);
        results.append(item);
      }
    }

    function sync() {
      entries.hidden = mode !== 'entries';
    }
    select.addEventListener('change', () => {
      mode = select.value;
      sync();
      // Choosing "regions, peoples and places" with none chosen yet changes
      // nothing until one is picked; the search is where to start.
      if (mode === 'entries' && !chosen.length) { search.focus(); return; }
      emit();
    });
    search.addEventListener('input', () => { drawResults(); });
    drawChips();
    sync();
    return box;
  }

  function create(context = {}) {
    const doc = context.document || {};
    const state = context.state || {};
    const request = context.fetch;
    const announce = context.announce || (() => {});
    const element = builder(doc);
    const cache = { sheet: null, worldData: null, data: null, pending: null, error: '' };
    let targetsCache = { sheet: null, rows: null };
    let editing = '';
    let composing = null;
    let structuredDraft = null;
    let editOnLoad = null;
    let draftSheet = null;
    let highlight = '';
    // The highlighted entry is brought into view once, not on every redraw.
    let reveal = false;
    let busy = false;
    let message = '';
    // An entry's infobox as the author is typing it, until it is saved or
    // cancelled (filingForm).
    const filingHeld = new Map();
    const originals = new WeakMap();
    const snapshot = draft => {
      const {title, text, tagsText, category, parent, scope, fields, data} = draft;
      return JSON.stringify({title, text, tagsText, category, parent, scope, fields, data});
    };
    function rememberDraft(draft) {
      if (!originals.has(draft)) originals.set(draft, snapshot(draft));
    }
    const changedDraft = draft => draft && originals.has(draft) && originals.get(draft) !== snapshot(draft);
    /* A new entry being written is kept on this device, by world, until it is
       saved or cancelled: a reload or another world does not take it. */
    const UNSAVED = 'cartovox:lore-entries-unsaved';
    const storage = doc.defaultView?.localStorage;
    function unsaved() {
      try { return JSON.parse(storage?.getItem(UNSAVED) || '{}') || {}; } catch { return {}; }
    }
    function keepUnsaved() {
      if (!storage || draftSheet !== sheetKey() || !state.activeWorldId) return;
      const kept = unsaved(), before = JSON.stringify(kept);
      const row = {
        entry: changedDraft(composing) ? { ...composing, named: undefined, openTools: undefined } : undefined,
        chart: changedDraft(structuredDraft) && !structuredDraft.slug ? structuredDraft : undefined,
      };
      if (row.entry || row.chart) kept[draftSheet] = row; else delete kept[draftSheet];
      if (JSON.stringify(kept) === before) return;
      try { storage.setItem(UNSAVED, JSON.stringify(kept)); } catch { /* full or blocked: kept for this session */ }
    }
    function readUnsaved(sheet) {
      const row = unsaved()[sheet] || {};
      composing = row.entry || null;
      structuredDraft = row.chart || null;
      for (const draft of [composing, structuredDraft]) if (draft) originals.set(draft, '');
    }

    globalThis.CartoVoxClose?.watch('lore-entry', () => {
      const draft = structuredDraft || composing;
      if (busy || changedDraft(draft)) return 'Entry in Compendium';
    }, async manual => {
      if (busy) return globalThis.CartoVoxClose.idle(() => busy);
      if (!manual || draftSheet !== sheetKey()) return;
      if (changedDraft(structuredDraft)) return saveStructured(structuredDraft);
      if (changedDraft(composing)) return saveNew(composing);
    });

    // The tag the page is narrowed to, or '' for every page.
    let tagFilter = '';
    // Start from a template and Add several (web/lore-starters.js).
    const starters = globalThis.AtlasLoreStarters?.create({ document: doc, state, fetch: request,
      render: () => render(), announce,
      made: () => { context.importChanged?.(); invalidate(); } }) || null;

    // Each member of a ring system has its own author files under the same world id.
    function sheetKey() {
      return JSON.stringify([state.activeWorldId, state.activeWorldData?.ring_system?.active_ring_id]);
    }

    function host() {
      return context.host?.() || doc.getElementById?.('dossier-content') || null;
    }

    function active() {
      return state.activeCodexView === 'lore';
    }

    async function api(body, world = state.activeWorldId) {
      const response = await request(`/api/worlds/${encodeURIComponent(world)}/lore-import`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      });
      const data = await response.json();
      if (!response.ok) {
        const error = new Error(data.error || t('The lore could not be read.'));
        error.status = response.status;
        throw error;
      }
      return data;
    }

    /** Read the catalog again for the open world. */
    function load() {
      const world = state.activeWorldId;
      if (!world || typeof request !== 'function') return Promise.resolve(null);
      const sheet = sheetKey();
      cache.sheet = sheet;
      cache.worldData = state.activeWorldData;
      cache.error = '';
      const job = api({ action: 'catalog' }, world).then(data => {
        if (cache.pending !== job) return null;
        cache.data = data;
        cache.error = '';
        return data;
      }).catch(error => {
        if (cache.pending === job) cache.error = error.message;
        return null;
      }).finally(() => {
        if (cache.pending === job) {
          cache.pending = null;
          if (sheet === sheetKey()) context.rerender?.();
        }
      });
      cache.pending = job;
      return job;
    }

    /** The catalog if it has been read for this world, starting a read when
        it has not (or when the world was saved since). Pages that list the
        author's lore draw without it and again when it arrives. */
    function current() {
      const world = state.activeWorldId;
      if (!world) return null;
      if (cache.sheet !== sheetKey()) {
        cache.data = null;
        load();
        return null;
      }
      if (cache.worldData !== state.activeWorldData && !cache.pending) load();
      return cache.data;
    }

    /** Forget the catalog: an import, a record edit or a merge changed it. */
    function invalidate() {
      cache.worldData = null;
      if (cache.sheet === sheetKey() && !cache.pending) load();
    }

    async function loadTargets() {
      const world = state.activeWorldId;
      const sheet = sheetKey();
      if (targetsCache.sheet === sheet && targetsCache.rows) return targetsCache.rows;
      const response = await request(`/api/worlds/${encodeURIComponent(world)}/gazetteer`);
      const data = await response.json();
      const rows = (data.entries || []).filter(row => SCOPE_KINDS.has(String(row.kind)));
      targetsCache = { sheet, rows };
      return rows;
    }

    /* Read the overrides, file one note in them and save; when another
       window saved first the note is filed again on what it saved. */
    async function updateOverrides(world, change) {
      const saved = await Helpers.updateLoreOverrides({ fetch: request, label: t('filing your lore') }, world, change);
      Helpers.adoptLoreOverrides(state, world, saved);
      return saved;
    }

    function track(task, control, working) {
      const tracker = typeof window !== 'undefined' && window.AtlasInteractionState?.track;
      return tracker ? tracker(doc, task, { control, working, region: host(),
        notice: { title: t('Still filing your lore'), detail: t('The world is being saved with it.') } }) : task();
    }

    async function run(task, control, working, done, detail = '') {
      if (busy) return;
      const world = state.activeWorldId;
      busy = true;
      message = working;
      render();
      try {
        await track(task, control, working);
        if (state.activeWorldId !== world) return;
        message = done;
        await load();
        announce('completed', done, detail);
      } catch (error) {
        message = t('Not saved. {reason}', { reason: error.message });
      } finally {
        busy = false;
        if (state.activeWorldId === world) render();
      }
    }

    /* Moving an entry: its category, what it applies to, or both. */
    function saveFiling(row, category, scope, control, { tags = row.tags || [], parent = row.saved_parent ?? row.parent ?? null,
                                                         fields = undefined, said = '' } = {}) {
      return run(async () => {
        if (row.source === 'imported') {
          // Its infobox is sent only when it changed, so a record's fields
          // stay the import's until the author edits one.
          const changedFields = fields !== undefined && JSON.stringify(fields) !== JSON.stringify(row.fields || {});
          let saved;
          try {
            saved = await api({ action: 'edit-record', id: row.batch, revision: row.revision, page_id: row.page,
                                type: category, scope, parent, ...(changedFields ? { fields } : {}) });
          } catch (error) {
            // Changed elsewhere: the record is read again and the form keeps
            // what the author typed (filingHeld), to save over the new one.
            if (error.status === 409) await load();
            throw error;
          }
          // An imported page's tags are its own front matter's, saved on the
          // revision the record edit left.
          if (!sameTags(tags, row.tags)) {
            saved = await api({ action: 'set-tags', id: row.batch, revision: saved.revision, page_id: row.page, tags });
          }
          context.importChanged?.();
        } else {
          const world = state.activeWorldId;
          await updateOverrides(world, held => withNote(held, row.slug, { category, scope, tags, parent, fields }));
          await context.refreshWorldData?.();
        }
        filingHeld.delete(row.id);
        editing = '';
        highlight = row.id;
        globalThis.CartovoxReading?.edited(state.activeWorldId, 'lore', highlight);
        reveal = true;
      }, control, t('Saving…'), said || t('{title} is filed as {category}.', { title: row.title, category: CATEGORY_LABELS[category] ? t(CATEGORY_LABELS[category]) : t('a note') }));
    }

    function saveSharing(row, players, control) {
      return run(async () => {
        if (row.source === 'imported') {
          await api({ action: 'edit-record', id: row.batch, revision: row.revision, page_id: row.page, players });
          context.importChanged?.();
        } else {
          const world = state.activeWorldId;
          await updateOverrides(world, held => withNote(held, row.slug, {
            category: row.category, scope: row.saved_scope, players }));
          await context.refreshWorldData?.();
        }
        highlight = row.id;
        globalThis.CartovoxReading?.edited(state.activeWorldId, 'lore', highlight);
        reveal = true;
      }, control, t('Saving…'), players ? t('{title} is shared with players, without its secrets.', { title: row.title })
        : t('{title} is kept from players.', { title: row.title }));
    }

    function saveNew(draft, control) {
      const title = String(draft.title || '').trim();
      if (!title) { message = t('Give the new entry a title first.'); render(); return null; }
      try { draft.tags = cleanTags(draft.tagsText); } catch (error) { message = error.message; render(); return null; }
      return run(async () => {
        const world = state.activeWorldId;
        const body = String(draft.text || '').trim();
        // An entry whose title stays keeps its own first line.
        const text = draft.slug && title === draft.savedTitle ? `${draft.heading}${body}\n` : `# ${title}\n\n${body}\n`;
        let slug = draft.slug || '';
        await updateOverrides(world, held => {
          if (!slug) slug = slugFor(title, held.notes || {});
          else if (draft.slug && held.notes?.[slug] !== draft.saved) throw new Error(t('This entry changed while you were editing.'));
          return withNote(held, slug, { text, category: draft.category, scope: draft.scope, tags: draft.tags || [],
                                        parent: draft.parent || null, fields: draft.fields || {} });
        });
        composing = null;
        highlight = `lore:note:${slug}`;
        globalThis.CartovoxReading?.edited(world, 'lore', highlight);
        reveal = true;
        await context.refreshWorldData?.();
      }, control, t('Saving…'), draft.slug ? t('Saved {name}', { name: title }) : t('{title} is written.', { title }),
         draft.slug ? t('Undo canon edit takes it back.') : '');
    }

    /* Opens the form on `draft`, unless one with unsaved words is there. */
    function openForm(draft) {
      const unfinished = changedDraft(composing);
      if (!unfinished) composing = draft;
      message = unfinished && draft !== composing ? t('This entry is not saved yet. Save or cancel it first.') : '';
      render();
      doc.getElementById?.('lore-new-title')?.focus?.();
    }

    /* A written entry opened in the form it was written in. The catalogue
       holds only an excerpt, so its words are read from the saved canon. */
    async function editWritten(row) {
      const world = state.activeWorldId;
      let saved;
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(world)}/lore_overrides`);
        saved = (await response.json()).overrides?.notes?.[row.slug];
      } catch { /* said below */ }
      if (state.activeWorldId !== world || !active()) return;
      if (typeof saved !== 'string') { message = t('This entry could not be read. Try again.'); render(); return; }
      const heading = saved.match(/^\s*#{1,6}\s+[^\n]+\n*/)?.[0] || '';
      editing = '';
      openForm({ slug: row.slug, saved, heading, savedTitle: row.title, title: row.title, text: saved.slice(heading.length).trim(),
                category: row.category, tagsText: (row.tags || []).join(', '), parent: row.saved_parent || null, fields: { ...row.fields },
                scope: row.saved_scope ? { ...row.saved_scope, entries: row.scope?.entries || [] } : null });
    }

    async function removeWritten(row, control) {
      if (!await context.confirm?.({ title: t('Delete {name}?', { name: row.title }),
        description: t('Undo canon edit takes it back.'), confirmLabel: t('Delete') })) return;
      if (composing?.slug === row.slug) composing = null;
      run(async () => {
        await updateOverrides(state.activeWorldId, held => {
          const out = { ...held, notes: { ...held.notes }, note_meta: { ...held.note_meta } };
          delete out.notes[row.slug];
          delete out.note_meta[row.slug];
          return out;
        });
        await context.refreshWorldData?.();
      }, control, t('Saving…'), t('Deleted {name}.', { name: row.title }), t('Undo canon edit takes it back.'));
    }

    function startStructured(kind, row = null) {
      const api_ = globalThis.AtlasLoreStructured;
      if (!api_?.KINDS.includes(kind)) return;
      editOnLoad = null;
      if (draftSheet !== sheetKey()) { draftSheet = sheetKey(); readUnsaved(draftSheet); }
      if (row && row.structured) {
        const cloned = JSON.parse(JSON.stringify(row.structured));
        structuredDraft = {
          kind: cloned.kind || kind,
          slug: row.slug || '',
          title: row.title || '',
          data: cloned,
          scope: row.saved_scope ? { ...row.saved_scope, entries: row.scope?.entries || [] } : null,
          tagsText: (row.tags || []).join(', '),
          parent: row.saved_parent || null,
        };
      } else {
        structuredDraft = {
          kind,
          slug: '',
          title: '',
          data: api_.defaultData(kind),
          scope: null,
          tagsText: '',
          parent: null,
        };
      }
      structuredDraft.category = row?.category || api_.KIND_CATEGORY[kind];
      structuredDraft.fields = { ...row?.fields };
      structuredDraft.originalAutoFields = row ? api_.infoboxFields(row.structured) : {};
    }

    function openStructured(kind, row = null, filing = false) {
      startStructured(kind, row);
      structuredDraft.filingOpen = filing;
      render();
      doc.getElementById?.(filing ? 'lore-filing-category' : 'ls-title')?.focus?.();
    }

    function saveStructured(draft, control) {
      const api_ = globalThis.AtlasLoreStructured;
      if (!api_) return null;
      const title = String(draft.title || '').trim();
      if (!title) { message = t('Give the entry a title first.'); render(); return null; }
      let tags = [];
      try { tags = cleanTags(draft.tagsText); } catch (error) { message = error.message; render(); return null; }
      const clean = api_.normalize(draft.kind, draft.data, draft.scope);
      const category = draft.category;
      const text = api_.renderMarkdown(title, clean, draft.scope);
      // Refresh the fields derived from the chart. An author may have added,
      // changed or cleared an infobox field through the page’s filing controls.
      const fields = { ...draft.fields };
      const generated = api_.infoboxFields(clean);
      for (const key of new Set([...Object.keys(draft.originalAutoFields), ...Object.keys(generated)])) {
        if (fields[key] !== draft.originalAutoFields[key]) continue;
        if (generated[key]) fields[key] = generated[key];
        else delete fields[key];
      }
      return run(async () => {
        const world = state.activeWorldId;
        let slug = draft.slug || '';
        await updateOverrides(world, held => {
          if (!slug) slug = slugFor(title, held.notes || {});
          return withNote(held, slug, {
            text, category, scope: draft.scope, tags,
            parent: draft.parent || null, fields, structured: clean,
          });
        });
        structuredDraft = null;
        highlight = `lore:note:${slug}`;
        globalThis.CartovoxReading?.edited(world, 'lore', highlight);
        reveal = true;
        await context.refreshWorldData?.();
      }, control, t('Saving…'), t('{title} is saved.', { title }));
    }

    function categorySelect(value, label, id) {
      const select = element('select', null, { 'aria-label': t('Category of {entry}', { entry: label }), id });
      for (const [key, text] of CATEGORIES) {
        select.append(element('option', key === 'note' ? t('Note (no category)') : t(text), { value: key }));
      }
      select.value = CATEGORY_LABELS[value] ? value : 'note';
      select.disabled = busy;
      return select;
    }

    /* A written page's infobox: a box for each field its kind is written
       with (world/lore_templates.py KIND_FIELDS), the author's own fields
       after them, and a row to add another. Nothing typed is dropped when
       the kind changes: a field the new kind does not name stays as the
       author's own. */
    function fieldsEditor(category, values, label, changed = () => {}, named = new Set()) {
      const box = element('fieldset', null, { class: 'lore-fields' });
      box.append(element('legend', t('Infobox')));
      const list = element('div', null, { class: 'lore-fields-list' });
      const add = element('div', null, { class: 'lore-fields-add' });
      const name = element('input', null, { type: 'text', maxlength: '60', 'aria-label': t('New field name for {entry}', { entry: label }),
                                            placeholder: t('Field') });
      const value = element('input', null, { type: 'text', maxlength: '2000', 'aria-label': t('New field value for {entry}', { entry: label }),
                                             placeholder: t('Value') });
      const more = element('button', t('Add a field'), { type: 'button', class: 'btn btn-ghost btn-sm' });
      add.append(name, value, more);
      box.append(list, add);
      let kind = category;
      let held = { ...(values || {}) };
      // ``named``: fields named but not filled yet, one just added or a
      // template's; the caller may keep the set so a redraw keeps them.
      function read() {
        for (const input of list.querySelectorAll?.('input[data-lore-field]') || []) {
          held[input.getAttribute('data-lore-field')] = input.value;
        }
        return held;
      }
      // The kind's fields in their order, then the author's: those filled
      // and those named.
      function fieldNames(own) {
        return [...own, ...new Set([...Object.keys(held), ...named])].filter((key, at, all) =>
          all.indexOf(key) === at && (own.includes(key) || String(held[key] || '').trim() || named.has(key)));
      }
      function draw() {
        list.replaceChildren();
        const own = (current()?.kind_fields || {})[kind] || [];
        // A field the world has answers for (a character's Faith: the
        // world's faiths) offers them, and still takes the author's words.
        const choices = (current()?.kind_choices || {})[kind] || {};
        const names = fieldNames(own);
        for (const key of names) {
          const row = element('label', null, { class: 'lore-catalog-field' });
          const input = element('input', null, { type: 'text', maxlength: '2000', 'data-lore-field': key,
                                                 'aria-label': t('{field} of {entry}', { field: key, entry: label }) });
          if (own.includes(key) && (choices[key] || []).length) {
            const id = `lore-field-choices-${kind}-${key}`.replace(/[^A-Za-z0-9_-]/g, '-');
            const list_ = element('datalist', null, { id });
            for (const choice of choices[key]) list_.append(element('option', null, { value: choice }));
            input.setAttribute('list', id);
            row.append(list_);
          }
          input.value = held[key] || '';
          input.disabled = busy;
          input.addEventListener('input', () => { held[key] = input.value; changed(values_()); });
          row.append(element('span', own.includes(key) ? t(key) : key), input);
          list.append(row);
        }
      }
      function values_() {
        return Object.fromEntries(Object.entries(read()).map(([key, text]) => [key, String(text || '').trim()])
          .filter(([key, text]) => key && text));
      }
      more.addEventListener('click', () => {
        const key = name.value.trim();
        if (!key) { name.focus(); return; }
        read();
        held[key] = value.value;
        named.add(key);
        name.value = '';
        value.value = '';
        draw();
        changed(values_());
        list.querySelector?.(`input[data-lore-field="${CSS_ESCAPE(key)}"]`)?.focus?.();
      });
      draw();
      // Every field the infobox shows, filled or not, in order: what a
      // template saved from this entry is written with.
      const shown = () => {
        read();
        return fieldNames((current()?.kind_fields || {})[kind] || []);
      };
      // A template's fields: its kind's are drawn by the kind, the rest are named.
      const use = (next, names) => {
        read();
        kind = next;
        for (const key of names) {
          if (!(key in held)) held[key] = '';
          named.add(key);
        }
        draw();
      };
      return { box, values: values_, kind: next => { read(); kind = next; draw(); }, shown, use };
    }

    /* The page another sits under: any page of the author's lore but this
       one and the pages already under it, which would make a loop. */
    function parentSelect(value, label, id, own = '') {
      const select = element('select', null, { id, 'aria-label': t('Parent page of {entry}', { entry: label }) });
      select.append(element('option', t('None: a page at the top'), { value: '' }));
      const rows = current()?.entries || [];
      const below = new Set(own ? [own] : []);
      for (let grown = true; grown;) {
        grown = false;
        for (const row of rows) {
          if (row.parent && below.has(row.parent) && !below.has(row.id)) { below.add(row.id); grown = true; }
        }
      }
      for (const row of [...rows].sort((a, b) => String(a.title).localeCompare(String(b.title)))) {
        if (below.has(row.id)) continue;
        select.append(element('option', `${row.title} · ${row.category_label}`, { value: row.id }));
      }
      select.value = value && [...select.options].some(option => option.value === value) ? value : '';
      select.disabled = busy;
      return select;
    }

    function structuredFiling(draft) {
      const title = draft.title || t(globalThis.AtlasLoreStructured.KIND_LABELS[draft.kind]);
      const details = element('details', null);
      details.open = Boolean(draft.filingOpen);
      details.append(element('summary', t('Page filing'), {
        title: t('Change the category, parent page and infobox fields of this entry.'),
      }));
      details.addEventListener('toggle', () => { draft.filingOpen = details.open; });
      const category = categorySelect(draft.category, title, 'lore-filing-category');
      const fields = fieldsEditor(draft.category, draft.fields, title, values => { draft.fields = values; });
      category.addEventListener('change', () => { draft.category = category.value; fields.kind(category.value); });
      const parent = parentSelect(draft.parent, title, 'lore-filing-parent', draft.slug ? 'lore:note:' + draft.slug : '');
      parent.addEventListener('change', () => { draft.parent = parent.value || null; });
      for (const [label, control] of [[t('Category'), category], [t('Under'), parent]]) {
        const field = element('label', null, { class: 'lore-catalog-field' });
        field.append(element('span', label), control);
        details.append(field);
      }
      details.append(fields.box);
      return details;
    }

    function tagsInput(value, label, id) {
      const input = element('input', null, { type: 'text', id, autocomplete: 'off', maxlength: '600',
        'aria-label': t('Tags of {entry}', { entry: label }), placeholder: t('war, north/coast, secret-society'),
        title: t('Words that group pages across categories, separated by commas or spaces. Make and colour tags on the Tags page.') });
      input.value = value;
      input.disabled = busy;
      // The tags this world already has, offered as the author types. Their
      // colours and explanations live on the Tags page (web/author-tags.js).
      const listId = `${id}-known`;
      doc.getElementById?.(listId)?.remove();
      input.addEventListener('focus', async () => {
        let saved;
        try { saved = await context.ensureTags?.(); } catch (_) { return; }
        if (!input.isConnected || !saved?.tags?.length) return;
        const list = element('datalist', null, { id: listId });
        for (const tag of saved.tags) list.append(element('option', null, { value: tag.name }));
        input.setAttribute('list', listId);
        input.after(list);
      }, { once: true });
      return input;
    }

    function composer() {
      const draft = composing;
      const name = draft.slug ? draft.savedTitle : t('the new entry');
      const heading = draft.slug ? t('Edit {name}', { name }) : t('Write a new entry');
      const box = element('section', null, { class: 'lore-catalog-new', id: 'lore-catalog-new', 'aria-label': heading });
      box.append(element('h2', heading));
      const title = element('input', null, { type: 'text', id: 'lore-new-title',
                                             'aria-label': draft.slug ? t('Title') : t('Title of the new entry'),
                                             placeholder: t('The Grey Blight'), maxlength: '120' });
      title.value = draft.title || '';
      title.addEventListener('input', () => { draft.title = title.value; });
      const suggest = element('button', t('Suggest names'), {type: 'button', class: 'btn btn-ghost btn-sm'});
      suggest.disabled = busy;
      suggest.addEventListener('click', () => {
        const world = state.activeWorldId;
        context.suggestNames?.({name: title.value || 'this lore entry'}, candidate => {
          if (state.activeWorldId !== world || composing !== draft) return;
          draft.title = candidate.name;
          render();
          doc.getElementById?.('lore-new-title')?.focus();
        });
      });
      const category = categorySelect(draft.category, name, 'lore-new-category');
      draft.fields = draft.fields || {};
      draft.named = draft.named || new Set();
      const infobox = fieldsEditor(draft.category, draft.fields, name, values => { draft.fields = values; },
                                   draft.named);
      category.addEventListener('change', () => { draft.category = category.value; infobox.kind(category.value); });
      const text = element('textarea', null, { rows: '8', 'aria-label': draft.slug ? t('Text') : t('Text of the new entry'),
                                               placeholder: t('What it is, where it reaches, what it costs…') });
      text.value = draft.text || '';
      text.addEventListener('input', () => { draft.text = text.value; });
      const field = (label, control) => {
        const wrap = element('label', null, { class: 'lore-catalog-field' });
        wrap.append(element('span', label), control);
        return wrap;
      };
      const scope = scopeControl(doc, { label: name, scope: draft.scope, loadTargets,
                                        onChange: value => { draft.scope = value; }, disabled: busy,
                                        idPrefix: 'lore-new-scope' });
      const save = element('button', t('Save entry'), { type: 'button', class: 'btn btn-primary btn-sm',
                                                      id: 'lore-new-save' });
      save.disabled = busy;
      save.addEventListener('click', () => saveNew(draft, save));
      const cancel = element('button', t('Cancel'), { type: 'button', class: 'btn btn-ghost btn-sm' });
      cancel.addEventListener('click', () => { composing = null; render(); });
      const tags = tagsInput(draft.tagsText || '', name, 'lore-new-tags');
      tags.addEventListener('input', () => { draft.tagsText = tags.value; });
      const parent = parentSelect(draft.parent, name, 'lore-new-parent', draft.slug ? `lore:note:${draft.slug}` : '');
      parent.addEventListener('change', () => { draft.parent = parent.value; });
      box.append(field(t('Title'), title), suggest, field(t('Category'), category), field(t('Tags'), tags),
                 field(t('Under'), parent), infobox.box, scope, field(t('Text'), text));
      const world = state.activeWorldId;
      // The catalogue redraws this form whenever its lore arrives or
      // changes; a tool the author opened stays open (and reads again) in
      // the redrawn form instead of folding under their click.
      const keepOpen = (panel, key) => {
        if (!panel) return panel;
        if (draft.openTools?.[key]) panel.open = true;
        panel.addEventListener('toggle', () => {
          draft.openTools = { ...(draft.openTools || {}), [key]: panel.open };
        });
        return panel;
      };
      const templates = globalThis.AtlasLoreWritingTools?.templates;
      if (templates) box.append(keepOpen(templates({document: doc, text, category,
        changed: () => { draft.text = text.value; draft.category = category.value; },
        fields: () => infobox.shown(), useFields: (kind, names) => infobox.use(kind, names),
        api: body => api(body, world),
        active: () => state.activeWorldId === world && composing === draft && box.isConnected}), 'templates'));
      const links = globalThis.AtlasLoreWritingTools?.links;
      if (links) box.append(keepOpen(links({document: doc, text, title: () => title.value,
        changed: () => { draft.text = text.value; }, api: body => api(body, world),
        active: () => state.activeWorldId === world && composing === draft && box.isConnected}), 'links'));
      const insert = element('button', t('Insert a name'), {type: 'button', class: 'btn btn-ghost btn-sm'});
      insert.disabled = busy;
      insert.addEventListener('click', () => context.insertName?.(text, title.value || 'this lore entry'));
      // A secret block (world/lore_scope.py split_secrets) at the cursor.
      const secret = element('button', t('Add a secret'), {type: 'button', class: 'btn btn-ghost btn-sm',
        title: t('A block only you see: players and readers never get it')});
      secret.disabled = busy;
      secret.addEventListener('click', () => {
        const at = text.selectionEnd ?? text.value.length;
        const before = text.value.slice(0, at).replace(/\s*$/, '');
        const after = text.value.slice(at).replace(/^\s*/, '');
        const block = `${before ? '\n\n' : ''}> [!secret]\n> `;
        text.value = before + block + (after ? `\n\n${after}` : '');
        const cursor = before.length + block.length;
        text.focus();
        text.setSelectionRange?.(cursor, cursor);
        draft.text = text.value;
      });
      box.append(insert, secret, save, cancel);
      return box;
    }

    /* The places this page names that the last rebuild changed
       (world/lore_scope.py _rebuild_changes), each a link to its page now. */
    function changesNote(row) {
      const note = element('div', null, { class: 'lore-entry-changes', role: 'note',
                                          'data-lore-changes': row.id });
      note.append(element('p', t('Changed since the rebuild'), { class: 'lore-entry-suggest-label' }));
      const list = element('ul', null, { role: 'list' });
      for (const change of row.changed) {
        const item = element('li', changeSentence(change));
        if (change.id) {
          item.append(' ', element('button', change.name || change.was_name, { type: 'button', class: 'ms-chip',
                                                                              'data-lore-open-entry': change.id }));
        }
        list.append(item);
      }
      note.append(list);
      // Read and understood: put away on this page until the next rebuild.
      const dismiss = element('button', t('Dismiss'), { type: 'button', class: 'btn btn-ghost btn-sm',
                                                        'data-lore-dismiss-changes': row.id,
                                                        'aria-label': t('Dismiss the changes noted on {title}', { title: row.title }) });
      dismiss.addEventListener('click', async () => {
        dismiss.disabled = true;
        try {
          await api({ action: 'dismiss-changes', page_id: row.id });
          row.changed = [];
          note.remove();
        } catch (error) {
          dismiss.disabled = false;
          message = t('Not saved. {reason}', { reason: error.message });
          render();
        }
      });
      note.append(dismiss);
      return note;
    }

    function entryCard(row) {
      const card = element('article', null, { class: `lore-entry${highlight === row.id ? ' is-highlighted' : ''}`,
                                              'data-lore-entry': row.id, tabindex: '-1' });
      card.append(element('h3', row.title));
      const source = row.source === 'imported'
        ? t('imported from {file}', { file: row.batch_title || t('a file') }) : t('written in CartoVox');
      const where = row.scope?.kind === 'world' ? t('the whole world')
        : row.scope?.kind === 'none' ? t('nothing yet') : row.scope?.label || '';
      card.append(element('p', t('{category} · applies to {where} · {source}', { category: row.category_label, where, source }),
                          { class: 'lore-entry-meta' }));
      // Who reads it: shared pages go into a campaign's player vault, their
      // secret blocks left out.
      const reach = [row.players ? t('Shared with players') : '',
        row.secrets === 1 ? t('1 secret, kept from players') : row.secrets > 1 ? t('{count} secrets, kept from players', { count: row.secrets }) : '']
        .filter(Boolean).join(' · ');
      if (reach) card.append(element('p', reach, { class: 'lore-entry-meta lore-entry-reach' }));
      if (row.excerpt) card.append(element('p', row.excerpt, { class: 'lore-entry-excerpt' }));
      if ((row.changed || []).length) card.append(changesNote(row));
      const links = element('div', null, { class: 'ms-chips' });
      // Where it sits in the page tree, and the pages under it.
      const above = (row.ancestors || []).at(-1);
      if (above) {
        links.append(element('button', t('Under {title}', { title: above.title }), { type: 'button', class: 'ms-chip',
                                                                                      'data-lore-open-entry': above.id }));
      }
      if ((row.children || []).length) {
        links.append(element('span', row.children.length === 1 ? t('1 page under it') : t('{count} pages under it', { count: row.children.length }),
                             { class: 'lore-entry-suggest-label' }));
      }
      for (const entry of row.scope?.entries || []) {
        const chip = element('button', entry.name, { type: 'button', class: 'ms-chip',
                                                     'data-lore-open-entry': entry.id });
        if (entry.missing) { chip.disabled = true; chip.title = t('No longer in this world'); }
        links.append(chip);
      }
      if (row.is?.id) {
        links.append(element('button', t('Is {name}', { name: row.is.name }), { type: 'button', class: 'ms-chip',
                                                             'data-lore-open-entry': row.is.id }));
      }
      if (links.childNodes.length) card.append(links);
      if ((row.tags || []).length) {
        // Each tag narrows the page to the pages that carry it.
        const tags = element('div', null, { class: 'ms-chips lore-entry-tags', role: 'group',
                                            'aria-label': t('Tags of {title}', { title: row.title }) });
        for (const tag of row.tags) {
          tags.append(element('button', `#${tag}`, { type: 'button', class: 'ms-chip lore-tag', 'data-lore-tag': tag,
                                                     'aria-pressed': sameTags([tag], [tagFilter]) ? 'true' : 'false' }));
        }
        card.append(tags);
      }
      const suggested = row.suggested_scope || [];
      if (suggested.length) {
        // An unfiled page that names places: offer to file it under them.
        const offer = element('div', null, { class: 'lore-entry-suggest', role: 'group',
                                             'aria-label': t('Places {entry} names', { entry: row.title }) });
        offer.append(element('span', t('Names'), { class: 'lore-entry-suggest-label' }));
        for (const entry of suggested) {
          offer.append(element('button', entry.name, { type: 'button', class: 'ms-chip',
                                                       'data-lore-open-entry': entry.id, title: entry.kind_label || undefined }));
        }
        const apply = element('button', suggested.length === 1 ? t('Apply to it') : t('Apply to these'), {
          type: 'button', class: 'btn btn-ghost btn-sm', 'data-lore-apply-suggested': row.id,
          'aria-label': t('File {entry} as applying to the places it names', { entry: row.title }),
        });
        apply.disabled = busy;
        apply.addEventListener('click', () => saveFiling(row, row.category, scopeValue('entries', suggested), apply, {
          said: t('{title} now applies to {places}.', { title: row.title, places: suggested.map(entry => entry.name).join(', ') }),
        }));
        offer.append(apply);
        card.append(offer);
      }
      const actions = element('div', null, { class: 'btn-row lore-entry-actions' });
      if (row.structured && globalThis.AtlasLoreStructured) {
        const editStructured = element('button', t('Edit structured'), {
          type: 'button', class: 'btn btn-ghost btn-sm', 'data-lore-edit-structured': row.id,
          'aria-label': t('Edit structured {entry}', { entry: row.title }),
        });
        editStructured.disabled = busy;
        editStructured.addEventListener('click', () => openStructured(row.structured.kind, row));
        actions.append(editStructured);
      }
      if (row.source === 'written') {
        const edit = element('button', t('Edit'), { type: 'button', class: 'btn btn-ghost btn-sm', 'aria-label': t('Edit {name}', { name: row.title }) });
        edit.disabled = busy;
        edit.addEventListener('click', () => editWritten(row));
        if (!row.structured) actions.append(edit);
      }
      const change = element('button', t('Change category or scope'), {
        type: 'button', class: 'btn btn-ghost btn-sm', 'aria-label': t('Change the category or scope of {entry}', { entry: row.title }),
      });
      change.disabled = busy;
      change.addEventListener('click', () => {
        if (row.structured && globalThis.AtlasLoreStructured) { openStructured(row.structured.kind, row, true); return; }
        editing = editing === row.id ? '' : row.id; render();
        doc.querySelector?.(`[data-lore-entry="${CSS_ESCAPE(row.id)}"] select`)?.focus(); });
      const read = element('button', t('Read it'), { type: 'button', class: 'btn btn-ghost btn-sm',
                                                  'aria-label': t('Read {entry}', { entry: row.title }) });
      read.addEventListener('click', () => {
        if (row.source === 'imported') context.openImported?.(row.batch, row.page);
        else context.openView?.('notes');
      });
      const dossier = element('button', t('Dossier'), { type: 'button', class: 'btn btn-ghost btn-sm',
                                                     'aria-label': t('Open the dossier of {entry}', { entry: row.title }) });
      dossier.addEventListener('click', () => context.openGazetteer?.(row.id));
      const share = element('button', row.players ? t('Stop sharing with players') : t('Share with players'), {
        type: 'button', class: 'btn btn-ghost btn-sm', 'data-lore-share': row.id, 'aria-pressed': row.players ? 'true' : 'false',
        title: t('A shared page goes into each campaign’s player vault, without its secrets'),
      });
      share.disabled = busy;
      share.addEventListener('click', () => saveSharing(row, !row.players, share));
      actions.append(change, read, dossier, share);
      if (row.source === 'written') {
        const remove = element('button', t('Delete'), { type: 'button', class: 'btn btn-ghost btn-sm', 'aria-label': t('Delete {name}', { name: row.title }) });
        remove.disabled = busy;
        remove.addEventListener('click', () => removeWritten(row, remove));
        actions.append(remove);
      }
      card.append(actions);
      if (row.source === 'written') card.append(attachments(row));
      if (editing === row.id) card.append(filingForm(row));
      return card;
    }

    /* A written page's files (world/lore_attachments.py): its pictures are
       its gallery in the Compendium, its other files download from there.
       Each change names the folder's revision, so a stale one is refused. */
    const ATTACH_ACCEPT = '.pdf,.txt,.rtf,.docx,.odt,.epub,.xlsx,.ods,.mp3,.ogg,.wav,.m4a,.png,.jpg,.jpeg,.gif,.webp';
    function attachments(row) {
      const box = element('div', null, { class: 'lore-entry-files', 'data-lore-files': row.id });
      const files = row.attachments || [];
      if (files.length) {
        const list = element('ul', null, { role: 'list', 'aria-label': t('Files attached to {title}', { title: row.title }) });
        for (const file of files) {
          const item = element('li', null);
          item.append(element('a', file.name, { href: `/api/worlds/${encodeURIComponent(state.activeWorldId)}/file/${file.path.split('/').map(encodeURIComponent).join('/')}`,
                                                download: file.name }));
          const off = element('button', t('Take off'), { type: 'button', class: 'btn btn-ghost btn-sm',
                                                         'aria-label': t('Take {name} off this page', { name: file.name }) });
          off.disabled = busy;
          off.addEventListener('click', () => run(async () => {
            await api({ action: 'note-detach', slug: row.slug, revision: row.attachments_revision, name: file.name });
            highlight = row.id;
          }, off, t('Saving…'), t('{name} taken off this page.', { name: file.name })));
          item.append(' ', off);
          list.append(item);
        }
        box.append(list);
      }
      const input = element('input', null, { type: 'file', accept: ATTACH_ACCEPT, hidden: true,
                                             'aria-label': t('Attach a file to {title}', { title: row.title }) });
      const pick = element('button', t('Attach a file'), { type: 'button', class: 'btn btn-ghost btn-sm',
                                                          'data-lore-attach': row.id,
                                                          title: t('A picture joins the page’s gallery; a PDF or other file downloads from its page') });
      pick.disabled = busy;
      pick.addEventListener('click', () => input.click());
      input.addEventListener('change', () => {
        const file = input.files?.[0];
        if (!file) return;
        if (file.size > 8 * 1024 * 1024) {
          message = t('{name} is larger than 8 MiB, the most one attachment can be.', { name: file.name });
          render();
          return;
        }
        run(async () => {
          const bytes = new Uint8Array(await file.arrayBuffer());
          let binary = '';
          for (let at = 0; at < bytes.length; at += 8192) binary += String.fromCharCode(...bytes.subarray(at, at + 8192));
          await api({ action: 'note-attach', slug: row.slug, revision: row.attachments_revision, name: file.name, data: btoa(binary) });
          highlight = row.id;
        }, pick, t('Saving…'), t('{name} attached. It goes into the Obsidian vault with the page.', { name: file.name }));
      });
      box.append(input, pick);
      return box;
    }

    function filingForm(row) {
      const box = element('div', null, { class: 'lore-entry-filing', role: 'group',
                                         'aria-label': t('Category and scope of {entry}', { entry: row.title }) });
      let scope = row.saved_scope || null;
      const category = categorySelect(row.category, row.title, `lore-filing-category`);
      // A page written here and an imported record both edit their infobox
      // (an imported note has none to show). What is typed is held until it
      // is saved, so a redraw -- or a save another window got in first --
      // never takes it away.
      const infobox = row.source === 'written' || row.category !== 'note'
        ? fieldsEditor(row.category, filingHeld.get(row.id) || row.fields, row.title,
                       values => { filingHeld.set(row.id, values); })
        : null;
      if (infobox) category.addEventListener('change', () => infobox.kind(category.value));
      const label = element('label', null, { class: 'lore-catalog-field' });
      label.append(element('span', t('Category')), category);
      const control = scopeControl(doc, { label: row.title, scope: row.saved_scope ? { ...row.saved_scope,
        entries: row.scope?.entries || [] } : null, loadTargets, onChange: value => { scope = value; },
        disabled: busy, idPrefix: 'lore-filing-scope' });
      const tags = tagsInput((row.tags || []).join(', '), row.title, 'lore-filing-tags');
      const tagsLabel = element('label', null, { class: 'lore-catalog-field' });
      tagsLabel.append(element('span', t('Tags')), tags);
      const parent = parentSelect(row.parent, row.title, 'lore-filing-parent', row.id);
      const initialTags = tags.value;
      const initialParent = parent.value;
      const parentLabel = element('label', null, { class: 'lore-catalog-field' });
      parentLabel.append(element('span', t('Under')), parent);
      const save = element('button', t('Save'), { type: 'button', class: 'btn btn-primary btn-sm',
                                                'aria-label': t('Save the category and scope of {entry}', { entry: row.title }) });
      save.disabled = busy;
      save.addEventListener('click', () => {
        let chosen;
        try { chosen = cleanTags(tags.value); } catch (error) { message = error.message; render(); return; }
        // A parent left as it was keeps the saved one, even one in the trash.
        saveFiling(row, category.value, scope, save, { tags: chosen, fields: infobox?.values(),
          parent: parent.value === initialParent ? (row.saved_parent ?? null) : (parent.value || null) });
      });
      const cancel = element('button', t('Cancel'), { type: 'button', class: 'btn btn-ghost btn-sm' });
      cancel.addEventListener('click', () => { filingHeld.delete(row.id); editing = ''; render(); });
      if (row.source === 'imported' && row.pins && scopeMode(scope) !== 'map') {
        box.append(element('p', row.pins === 1 ? t('Its 1 pin on the map stays as well.') : t('Its {count} pins on the map stay as well.', { count: row.pins }),
                           { class: 'side-note' }));
      }
      globalThis.CartoVoxClose?.watch('filing', () => editing === row.id && box.isConnected
        && (category.value !== row.category || tags.value !== initialTags || parent.value !== initialParent
          || scope !== (row.saved_scope || null) || filingHeld.has(row.id))
        && 'Entry details in Compendium', manual => {
        if (manual && !busy) save.click();
        return globalThis.CartoVoxClose.idle(() => busy);
      });
      box.append(label, tagsLabel, parentLabel, ...(infobox ? [infobox.box] : []), control, save, cancel);
      return box;
    }

    /* The page is drawn again when the catalog arrives, which a refresh of
       the saved world starts while the author may be writing a new entry. */
    function render() {
      // A button (Start from a template, Add several, an entry's own) keeps
      // the focus through the redraw as a box being typed in does.
      Helpers.keepFocus(host() || doc, draw);
    }

    /* The pages that sit under others, nested as the tree they make
       (world/lore_scope.py _page_tree); pages with no place in it are left
       to their categories above. */
    function pageTree(rows) {
      const shown = new Set(rows.map(row => row.id));
      const children = new Map();
      for (const row of rows) {
        if (!row.parent || !shown.has(row.parent)) continue;
        children.set(row.parent, [...(children.get(row.parent) || []), row]);
      }
      if (!children.size) return null;
      const branch = row => {
        const item = element('li', null);
        item.append(element('button', row.title, { type: 'button', class: 'lore-tree-page', 'data-lore-open-entry': row.id,
                                                   title: row.category_label }));
        const under = children.get(row.id) || [];
        if (under.length) {
          const list = element('ul', null, { role: 'list' });
          for (const child of under) list.append(branch(child));
          item.append(list);
        }
        return item;
      };
      const section = element('section', null, { class: 'lore-category lore-tree', id: 'lore-page-tree' });
      section.append(element('h2', t('Page tree')));
      const list = element('ul', null, { role: 'list' });
      for (const row of rows) {
        if (children.has(row.id) && !(row.parent && shown.has(row.parent))) list.append(branch(row));
      }
      section.append(list);
      return section;
    }

    /* Every tag in use, each narrowing the page to the pages that carry it. */
    function tagBar(tags) {
      const bar = element('div', null, { class: 'ms-chips lore-catalog-tags', role: 'group',
                                         'aria-label': t('Show the pages with a tag'), id: 'lore-catalog-tags' });
      bar.append(element('span', t('Tags'), { class: 'lore-entry-suggest-label' }));
      const all = element('button', t('All pages'), { type: 'button', class: 'ms-chip', 'data-lore-tag': '',
                                                      'aria-pressed': tagFilter ? 'false' : 'true' });
      bar.append(all);
      for (const row of tags) {
        const chip = element('button', `#${row.tag}`, { type: 'button', class: 'ms-chip lore-tag', 'data-lore-tag': row.tag,
                                                         'aria-pressed': sameTags([row.tag], [tagFilter]) ? 'true' : 'false' });
        chip.append(element('small', String(row.count)));
        bar.append(chip);
      }
      return bar;
    }

    function needleOf() {
      return String(state.codexSearchQuery || '').trim().toLowerCase();
    }

    function draw() {
      if (!active()) return;
      const target = host();
      if (!target) return;
      const world = state.activeWorldId;
      const sheet = sheetKey();
      if (editOnLoad && editOnLoad.sheet !== sheet) editOnLoad = null;
      if (draftSheet !== sheet) { readUnsaved(sheet); draftSheet = sheet; }
      else keepUnsaved();
      const typesOpen = Boolean(target.querySelector?.('.lore-chart-menu')?.open);
      target.replaceChildren();
      const page = element('div', null, { class: 'lore-catalog' });
      // After the fields' own handlers have written the draft.
      for (const kind of ['input', 'change', 'click']) page.addEventListener(kind, keepUnsaved);
      target.append(page);
      page.append(element('h1', t('Your lore')));
      if (!world) {
        page.append(element('p', t('Open a world to file its lore.')));
        return;
      }
      const data = current();
      let openedEntry = false;
      if (editOnLoad?.sheet === sheet && data && !cache.pending && !cache.error) {
        const row = data.entries.find(item => item.id === editOnLoad.entry);
        editOnLoad = null;
        if (row?.structured) {
          editing = '';
          startStructured(row.structured.kind, row);
          openedEntry = true;
        } else if (row?.source === 'written') {
          editWritten(row);
        } else if (!row) {
          editing = '';
          message = t('No longer in this world');
        }
      }
      page.append(element('p', message, { role: 'status', 'aria-live': 'polite', id: 'lore-catalog-status' }));
      if (editOnLoad) {
        page.append(element('p', cache.error || t('Reading your lore…'), { role: 'status' }));
        if (cache.error) {
          const retry = element('button', t('Try again'), { type: 'button', class: 'btn btn-ghost btn-sm',
            title: t('Reload your lore') });
          retry.addEventListener('click', () => { load(); render(); });
          page.append(retry);
        }
        return;
      }
      if (structuredDraft && globalThis.AtlasLoreStructured) {
        page.append(globalThis.AtlasLoreStructured.createEditor(doc, {
          draft: structuredDraft,
          busy,
          scopeControl: opts => scopeControl(doc, opts),
          loadTargets,
          tagsInput,
          filing: structuredFiling(structuredDraft),
          onSave: (draft, control) => saveStructured(draft, control),
          onCancel: () => {
            const slug = structuredDraft.slug;
            structuredDraft = null;
            render();
            const back = slug && doc.querySelector(`[data-lore-edit-structured="${CSS_ESCAPE('lore:note:' + slug)}"]`);
            (back || doc.getElementById('lore-chart-types'))?.focus();
          },
        }));
        rememberDraft(structuredDraft);
        if (openedEntry) doc.getElementById('ls-title')?.focus();
        return;
      }
      page.append(element('p', t('Regenerating the world never touches your lore.'),
        { class: 'lore-catalog-intro', 'data-hint': '' }));
      const bar = element('div', null, { class: 'btn-row lore-catalog-bar' });
      const write = element('button', t('Write a new entry'), { type: 'button', class: 'btn btn-primary btn-sm',
                                                             id: 'lore-catalog-write' });
      write.disabled = busy;
      write.addEventListener('click', () => {
        structuredDraft = null;
        openForm(composing && !composing.slug ? composing : { title: '', text: '', category: 'note', scope: null });
      });
      const bring = element('button', t('Import lore'), { type: 'button', 'data-tip': 'Review files and choose what to add to this world’s lore.', class: 'btn btn-ghost btn-sm' });
      bring.addEventListener('click', () => context.openView?.('lore_import'));
      bar.append(write, bring);
      if (globalThis.AtlasLoreStructured) {
        const chartDoors = [
          ['btn-open-magic', 'lore-structured-magic'],
          ['btn-open-pantheon', 'lore-structured-pantheon'],
          ['btn-open-factions', 'lore-structured-faction'],
        ];
        const types = element('details', null, { class: 'lore-chart-menu' });
        types.open = typesOpen;
        types.append(element('summary', t('Charts and magic'), { id: 'lore-chart-types',
          class: 'btn btn-ghost btn-sm', title: t('Write a magic system, pantheon or faction chart') }));
        for (const [doorId, id] of chartDoors) {
          const door = doc.getElementById(doorId);
          if (!door) continue;
          const btn = element('button', t(globalThis.AtlasLoreStructured.KIND_LABELS[door.dataset.loreStructured]), {
            type: 'button', class: 'btn btn-ghost btn-sm', id, title: door.dataset.tip || door.title,
          });
          btn.disabled = busy;
          btn.addEventListener('click', () => door.click());
          types.append(btn);
        }
        bar.append(types);
      }
      if (starters) {
        const template = element('button', t('Start from a template'), { type: 'button', class: 'btn btn-ghost btn-sm',
                                                                          id: 'lore-catalog-template',
                                                                          title: t('Make a set of pages from this world, a writer’s bible or a game master’s world book; you see every page before anything is made') });
        template.addEventListener('click', () => starters.open('sets'));
        const several = element('button', t('Add several'), { type: 'button', class: 'btn btn-ghost btn-sm',
                                                              id: 'lore-catalog-several',
                                                              title: t('Make one page for each name in a list you paste, one name per line') });
        several.addEventListener('click', () => starters.open('several'));
        bar.append(template, several);
      }
      page.append(bar);
      if (composing) { page.append(composer()); rememberDraft(composing); }
      // A Compendium with only generated pages is offered the lore sets.
      const panel = starters?.element({ offer: Boolean(data) && !(data.entries || []).length && !needleOf() });
      if (panel) page.append(panel);
      if (!data) {
        page.append(element('p', cache.error || t('Reading your lore…'), { class: 'side-note' }));
        return;
      }
      // The Compendium's search box narrows this page too.
      const needle = needleOf();
      const known = (data.tags || []).map(row => row.tag);
      if (tagFilter && !known.some(tag => sameTags([tag], [tagFilter]))) tagFilter = '';
      const rows = (data.entries || []).filter(row => !needle || [row.title, row.category_label, row.excerpt,
        row.scope?.label, globalThis.AtlasLoreStructured?.searchBlob?.(row.structured) || '',
        ...(row.aliases || []), ...(row.tags || []).map(tag => `#${tag}`)]
        .some(text => String(text || '').toLowerCase().includes(needle)))
        .filter(row => !tagFilter || (row.tags || []).some(tag => sameTags([tag], [tagFilter])));
      if (known.length) page.append(tagBar(data.tags));
      if (needle && !rows.length && (data.entries || []).length) {
        page.append(element('p', t('Nothing of yours mentions “{query}”.', { query: state.codexSearchQuery }), { class: 'side-note' }));
        return;
      }
      if (!rows.length) {
        page.append(element('p', t('Nothing of yours yet.'), { class: 'empty-state' }));
        return;
      }
      const jump = element('nav', null, { class: 'lore-catalog-jump', 'aria-label': t('Categories') });
      for (const category of data.categories || []) {
        if (!category.count) continue;
        jump.append(element('a', `${category.plural} (${category.count})`, { href: `#lore-category-${category.id}`,
                                                                             'data-lore-jump': category.id }));
      }
      page.append(jump);
      for (const category of data.categories || []) {
        const group = rows.filter(row => row.category === category.id);
        if (!group.length) continue;
        const section = element('section', null, { class: 'lore-category', id: `lore-category-${category.id}` });
        section.append(element('h2', category.plural));
        for (const row of group) section.append(entryCard(row));
        page.append(section);
      }
      const tree = pageTree(rows);
      if (tree) page.append(tree);
      if (highlight && reveal) {
        reveal = false;
        const card = target.querySelector?.(`[data-lore-entry="${CSS_ESCAPE(highlight)}"]`);
        card?.scrollIntoView?.({ block: 'center' });
        card?.focus?.({ preventScroll: true });
      }
    }

    function onClick(event) {
      if (!active()) return;
      const open = event.target?.closest?.('[data-lore-open-entry]');
      if (open) { event.preventDefault(); context.openGazetteer?.(open.getAttribute('data-lore-open-entry')); return; }
      const tag = event.target?.closest?.('[data-lore-tag]');
      if (tag) {
        event.preventDefault();
        const chosen = tag.getAttribute('data-lore-tag') || '';
        tagFilter = chosen && !sameTags([chosen], [tagFilter]) ? chosen : '';
        render();
        doc.querySelector?.(`#lore-catalog-tags [data-lore-tag="${CSS_ESCAPE(tagFilter)}"]`)?.focus?.();
        return;
      }
      const jump = event.target?.closest?.('[data-lore-jump]');
      if (jump) {
        event.preventDefault();
        doc.getElementById?.(`lore-category-${jump.getAttribute('data-lore-jump')}`)?.scrollIntoView?.({ block: 'start' });
      }
    }

    let initialized = false;
    function init() {
      if (initialized) return controller;
      initialized = true;
      host()?.addEventListener?.('click', onClick);
      return controller;
    }

    /** Open the page on one entry, or on a new one (optionally of the whole
        world), from a link anywhere in the Compendium or a dossier's Edit. */
    function show({ entry = '', compose = null, edit = false, tag = null, structured = '' } = {}) {
      editOnLoad = null;
      highlight = String(entry || '');
      if (entry || structured || compose) tagFilter = '';
      if (tag !== null) tagFilter = String(tag || '');
      reveal = Boolean(highlight);
      editing = edit ? highlight : '';
      message = '';
      if (structured) {
        // A second door to the open editor must preserve the author’s draft.
        if (draftSheet !== sheetKey() || structuredDraft?.kind !== structured) startStructured(structured);
        context.openView?.('lore');
        render();
        doc.getElementById?.('ls-title')?.focus?.();
        return;
      }
      // A dossier or search hit may be the first visit to Your lore.
      // Resolve its stable id when the catalogue arrives, including on reload.
      structuredDraft = null;
      if (edit && entry) editOnLoad = { sheet: sheetKey(), entry };
      let fresh = null;
      if (compose) {
        if (draftSheet !== sheetKey()) { draftSheet = sheetKey(); readUnsaved(draftSheet); structuredDraft = null; }
        // 'world', or the entries a dossier's "Write lore about it" names.
        const entries = scopeValue('entries', compose.scope?.entries);
        fresh = { title: '', text: '', category: compose.category || 'note',
                  scope: compose.scope === 'world' ? { world: true } : entries };
      }
      message = '';
      context.openView?.('lore');
      // Already on the page, opening it again does not redraw it.
      render();
      if (fresh) openForm(fresh);
    }

    const controller = Object.freeze({ init, render, load, current, invalidate, show, loadTargets });
    return controller;
  }

  // CSS.escape is a browser global; node tests have none and never need it.
  function CSS_ESCAPE(value) {
    return typeof CSS !== 'undefined' && CSS.escape ? CSS.escape(String(value)) : String(value).replace(/["\\]/g, '\\$&');
  }

  return { create, scopeControl, scopeValue, scopeMode, matchTargets, slugFor, withNote, cleanTags, changeSentence,
           CATEGORIES, CATEGORY_LABELS, SCOPE_KINDS, SCOPE_MODES, MAX_SCOPE_ENTRIES };
}));
