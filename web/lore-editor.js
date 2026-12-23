(function attachAtlasLoreEditor(root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasLoreEditor = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function loreEditorModule() {
  'use strict';
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  function create(context = {}) {
    const document = context.document || {};
    const state = context.state || {};
    const elements = context.elements || {};
    const request = context.fetch;
    let renameSuggestion = null;
    const escapeHtml = context.escapeHtml || (value => String(value ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;'}[c])));
    const updateActiveWorldBadge = context.updateActiveWorldBadge || (() => {});
    const renderActiveCodexView = context.renderActiveCodexView || (() => {});
    const renderWorldDashboard = context.renderWorldDashboard || (() => {});
    const announceInteraction = context.announceInteraction || (() => {});
    /* The job dock shows a rebuild's progress; the editor only starts it. */
    const followJob = context.followJob || (() => {});
    /* The Compendium's answer actions wait for the saved answers; told
       here once they are read. */
    const answersRead = context.answersRead || (() => {});
    const openExternal = context.openExternal || (() => {});
    const schedule = context.setTimeout
      || ((callback, delay) => globalThis.setTimeout(callback, delay));
    /* Natural regions come from the physiography report the Lands browser
       loads, not from the lore, so the editor asks for them by hook. */
    const landRegions = context.landRegions || (() => []);
    const groupLandRegions = context.groupLandRegions || (regions => [{ key: '', regions }]);
    const landformLabel = context.landformLabel || (key => String(key || ''));
    const loadLandGazetteer = context.loadLandGazetteer || null;
    const invalidateLands = context.invalidateLands || (() => {});
    const trackWork = (task, options) => Helpers.trackWork(task, options, document);
    let initialized = false;
    let pendingNoteSave = null;
    /* Counts saves, so a save's "saved" line is put back to the resting
       line by its own timer only, not by an earlier save's. */
    const unwritten = new Map();
    const oversized = new Set();
    let writingCanon = 0;
    globalThis.CartoVoxClose?.watch('lore-drafts', () =>
      (unwritten.size || oversized.size) && 'Drafts in the lore editor', () => {
      for (const [world, drafts] of [...unwritten]) writeLoreDrafts(drafts, world);
    });
    globalThis.CartoVoxClose?.watch('lore-note', () => pendingNoteSave && 'A note in Compendium',
      () => pendingNoteSave);
    globalThis.CartoVoxClose?.watch('canon', () => writingCanon && 'Lore edits in Compendium',
      () => globalThis.CartoVoxClose.idle(() => writingCanon));
    let saveCount = 0;
    const ownedListeners = [];
    /* Every canon edit is a whole-document save, so undo is the document the
       server last acknowledged before it. The stacks belong to one world and
       start empty whenever that world's edits are read afresh. */
    const HISTORY_LIMIT = 30;
    const clone = Helpers.cloneJson;
    const history = { world: null, saved: null, undo: [], redo: [] };
    function resetHistory() {
      history.world = state.activeWorldId || null;
      history.saved = clone(state.loreOverrides || emptyOverrides());
      history.undo = [];
      history.redo = [];
      renderHistory();
    }
    /* `before` is the document the save replaced: what Undo puts back. It is
       the server's, so an edit saved meanwhile elsewhere is not in it twice. */
    function remember(label, saved, before = null) {
      if (history.world !== state.activeWorldId) return;
      const previous = before || history.saved;
      if (!Helpers.sameJson(previous, saved)) {
        history.undo.push({ overrides: clone(previous), label });
        if (history.undo.length > (globalThis.AtlasUndoDepth?.steps?.(HISTORY_LIMIT) ?? HISTORY_LIMIT)) history.undo.shift();
        history.redo = [];
      }
      history.saved = clone(saved);
      renderHistory();
    }
    function renderHistory() {
      const undo = document.getElementById?.('le-undo');
      const redo = document.getElementById?.('le-redo');
      // The tooltip and the screen-reader description both name the edit.
      const name = (button, verb, stack) => {
        if (!button) return;
        button.disabled = !stack.length;
        const label = stack.length ? stack.at(-1).label : '';
        const text = verb === 'Undo' ? (label ? t('Undo {label}', { label }) : t('Nothing to undo'))
          : (label ? t('Redo {label}', { label }) : t('Nothing to redo'));
        button.title = text;
        button.setAttribute?.('aria-description', text);
      };
      name(undo, 'Undo', history.undo);
      name(redo, 'Redo', history.redo);
    }

    function listen(target, type, handler, options) {
      if (!target || typeof target.addEventListener !== 'function') return;
      target.addEventListener(type, handler, options);
      ownedListeners.push({ target, type, handler, options });
    }
    /* "Rename the whole world" can move the world's folder, and with it its
       id (web/world-folder.js). It is the same world: its undo steps stay. */
    listen(document, 'cartovox:world-moved', event => {
      const { from, to } = event?.detail || {};
      if (from && to && history.world === from) history.world = to;
    });
    /* A canon save made outside this editor (Describe everything, a note
       filed from a page) is a step its Undo takes back too. */
    listen(document, 'cartovox:lore-saved', event => {
      const { worldId, label, overrides, replaced } = event?.detail || {};
      if (!overrides || worldId !== state.activeWorldId) return;
      remember(label || t('the last canon edit'), overrides, replaced);
    });

/* A word of the interface in the reader's language, English without one. */
function say(key) {
  return globalThis.AtlasInterfaceLanguage?.t?.(key) || key;
}

function emptyOverrides() {
  return { renames: {}, realms: {}, cultures: {}, religions: {},
           trade: {}, places_of_power: {}, timeline: { append: [], eras: {} },
           story_hooks: { append: [] }, presentation: { political_detail: null },
           notes: {}, note_meta: {}, diplomacy: { pairs: {}, vassals: {} },
           provinces: { size: 'balanced', edits: {} },
           regiments: { edits: {}, added: [], removed: [] },
           markets: { edits: {} } };
}

async function loadLoreOverrides() {
  showConflict(null);
  if (!state.activeWorldId) {
    state.loreOverrides = emptyOverrides(); state.loreSaved = null; populateLoreEditor(); return;
  }
  const worldId = state.activeWorldId;
  const status = document.getElementById('lore-editor-status');
  try {
    const res = await request(`/api/worlds/${worldId}/lore_overrides`);
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || t('The canon edits could not be read'));
    // The copy and the revision its saves must name, together.
    if (!Helpers.adoptLoreOverrides(state, worldId,
      { overrides: data.overrides || emptyOverrides(), revision: data.revision })) return;
    resetHistory();
    answersRead();
    if (status && status.dataset.unreadable) {
      status.textContent = ''; status.style.color = ''; delete status.dataset.unreadable;
    }
  } catch (e) {
    // An empty form over a file the server refused to read looks exactly
    // like erased edits. Say what happened; the server refuses saves too.
    state.loreOverrides = emptyOverrides();
    state.loreSaved = null;
    if (status) {
      status.textContent = 'error: ' + e.message;
      status.style.color = 'var(--danger)';
      status.dataset.unreadable = '1';
    }
  }
  // Read afresh, so every field shows the saved world again, and then
  // the author's unsaved words over it.
  filled.clear();
  populateLoreEditor();
  if (state.activeWorldId !== worldId) return;
  const restored = restoreLoreDrafts();
  if (restored && status && !status.dataset.unreadable) {
    status.textContent = restored === 1 ? t('1 unsaved field kept from last time')
      : t('{count} unsaved fields kept from last time', { count: restored });
    status.style.color = '';
  }
  // Setting the kept words aside is the author's choice, beside them.
  if (restored) showConflict(KEPT_DRAFTS, { translated: true });
}

function leLore() {
  return (state.activeWorldData && state.activeWorldData.lore) || null;
}

function leRenameOptions(kind) {
  const lore = leLore();
  const summary = state.activeWorldData && state.activeWorldData.summary;
  const names = (summary && summary.names) || {};
  if (!lore) return [];
  if (kind === 'realm') return lore.realms.map((r, i) => ({ value: r.id || r.name, label: r.name + ' (C' + (i + 1) + ')' }));
  if (kind === 'city') return lore.realms.map((r, i) => ({ value: 'C' + (i + 1), label: r.capital + ' (C' + (i + 1) + ')' }));
  if (kind === 'power') return (lore.places_of_power || []).map((p, i) => ({ value: 'P' + (i + 1), label: p.name }));
  if (kind === 'culture') return lore.cultures.map(c => ({ value: c.id || c.name, label: c.name }));
  if (kind === 'religion') return lore.religions.map(r => ({ value: r.id || r.name, label: r.name }));
  if (kind === 'town') {
    return Object.entries(names.cities || {}).map(([k, v]) => ({ value: k, label: v + ' (' + k + ')' }));
  }
  if (kind === 'region') {
    const regions = (landRegions() || []).filter(region => region && region.id != null);
    return groupLandRegions(regions).flatMap(group => group.regions.map(region => ({
      value: String(region.id),
      label: `${region.name || region.label || region.id} · ${region.label || group.key}`,
      group: landformLabel(group.key),
    })));
  }
  if (kind === 'continent') return Object.entries(names.continents || {}).map(([k, v]) => ({ value: k, label: v + ' (' + k + ')' }));
  if (kind === 'ocean') return Object.entries(names.oceans || {}).map(([k, v]) => ({ value: k, label: v + ' (' + k + ')' }));
  const geographicBucket = {
    range: 'ranges', river: 'rivers', lake: 'lakes', water: 'waters',
    desert: 'deserts',
  }[kind];
  if (geographicBucket) {
    return Object.entries(names[geographicBucket] || {}).map(([key, value]) => ({
      value: key, label: `${value} (${key})`,
    }));
  }
  return [];
}

/* Long lists read better grouped: natural regions come grouped by
   landform, so an author hunting for one hill among a hundred finds the
   Hills group rather than a 600-entry flat list. */
function renameTargetMarkup(opts, option) {
  if (!opts.some(o => o.group)) return opts.map(o => option(o.value, o.label)).join('');
  const groups = new Map();
  opts.forEach(o => {
    const key = o.group || 'Other';
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(o);
  });
  return [...groups.entries()].map(([label, rows]) =>
    `<optgroup label="${escapeHtml(label)}">${rows.map(o => option(o.value, o.label)).join('')}</optgroup>`).join('');
}

/* What the editor last put in each field it fills from the saved world.
   A field that has moved off that value holds the author's unsaved draft,
   and a refresh of the saved world -- a label redraw finishing, a save made
   in another section -- leaves it alone. Opening the world's lore afresh
   (another world, Load the latest) and the field's own Apply hand the
   field back to the saved world. */
const filled = new Map();

function fillField(field, value) {
  if (!field) return;
  const last = filled.get(field.id);
  const draft = last && last.world === state.activeWorldId
    && field.value !== last.value && field.value !== value;
  if (draft) return;
  if (field.value !== value) field.value = value;
  filled.set(field.id, { world: state.activeWorldId, value });
}

/* Typed, unsaved text in the editor's own fields outlives the editor.
   Each keystroke keeps the field's draft on this computer, per world, so
   closing the editor, leaving the world or quitting loses nothing, and
   opening the world's lore again puts every draft back where it was
   typed (with the realm, era or place it was typed for). A draft goes
   when its field is saved or cleared back to what the world holds, and
   when the author asks for the latest lore. The raw JSON box is kept
   too, with the lore it was started from, so its stale-save guard still
   knows, after a restart, what the draft began as. */
const LORE_DRAFT_PREFIX = 'cartovox.loreEditorDraft.v1:';
const LORE_DRAFT_FIELDS = Object.freeze({
  'le-world-name': [],
  'le-rename-new': ['le-rename-kind', 'le-rename-target'],
  'le-realm-motto': ['le-realm-select'], 'le-realm-ruler': ['le-realm-select'],
  'le-event-year': ['le-era-select'], 'le-event-text': ['le-era-select'],
  'le-hook-title': [], 'le-hook-category': [], 'le-hook-synopsis': [],
  'le-note-slug': [], 'le-note-text': [],
  'le-json': [],
});
const LORE_DRAFT_LIMIT = 200_000;
// The raw JSON is the whole document: a large world's lore runs longer.
const LORE_JSON_DRAFT_LIMIT = 2_000_000;

function loreDraftKey(world = state.activeWorldId) {
  return world ? LORE_DRAFT_PREFIX + world : null;
}

function readLoreDrafts(world = state.activeWorldId) {
  if (unwritten.has(world)) return unwritten.get(world);
  const key = loreDraftKey(world);
  if (!key) return {};
  try {
    const parsed = JSON.parse(globalThis.localStorage?.getItem(key) || '{}');
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : {};
  } catch (error) {
    return {};
  }
}

function writeLoreDrafts(drafts, world = state.activeWorldId) {
  const key = loreDraftKey(world);
  if (!key) return;
  try {
    if (Object.keys(drafts).length) globalThis.localStorage?.setItem(key, JSON.stringify(drafts));
    else globalThis.localStorage?.removeItem(key);
    unwritten.delete(world);
  } catch (error) { unwritten.set(world, drafts); }
}

/* What a field holds when nothing is typed in it: the saved world's value
   for the fields the editor fills, empty for the ones it leaves blank. */
function loreFieldBaseline(field) {
  const last = filled.get(field.id);
  return last && last.world === state.activeWorldId ? last.value : '';
}

function keepLoreDraft(field) {
  if (!field || !Object.hasOwn(LORE_DRAFT_FIELDS, field.id) || !state.activeWorldId) return;
  const drafts = readLoreDrafts();
  const value = String(field.value ?? '');
  const limit = field.id === 'le-json' ? LORE_JSON_DRAFT_LIMIT : LORE_DRAFT_LIMIT;
  if (value !== loreFieldBaseline(field) && value.length > limit) oversized.add(field.id);
  else oversized.delete(field.id);
  if (value === loreFieldBaseline(field) || value.length > limit) delete drafts[field.id];
  else {
    const where = {};
    for (const id of LORE_DRAFT_FIELDS[field.id]) where[id] = document.getElementById(id)?.value || '';
    const began = drafts[field.id]?.base;
    drafts[field.id] = { value, where };
    // The JSON the draft began from, kept from its first keystroke.
    if (field.id === 'le-json') drafts[field.id].base = typeof began === 'string' ? began : loreFieldBaseline(field);
  }
  writeLoreDrafts(drafts);
}

/* The drafts of fields whose words were just saved. */
function forgetLoreDrafts(ids) {
  const drafts = readLoreDrafts();
  const before = Object.keys(drafts).length;
  for (const id of ids) { oversized.delete(id); delete drafts[id]; }
  if (Object.keys(drafts).length !== before) writeLoreDrafts(drafts);
}

/* After a save, a field that is back at the world's value no longer holds
   a draft. */
function settleLoreDrafts() {
  const drafts = readLoreDrafts();
  let changed = false;
  for (const id of Object.keys(drafts)) {
    const field = document.getElementById(id);
    if (field && String(field.value ?? '') === loreFieldBaseline(field)) { delete drafts[id]; changed = true; }
  }
  if (changed) writeLoreDrafts(drafts);
}

/* Put the kept drafts back into a freshly opened editor; the count. */
function restoreLoreDrafts() {
  const drafts = readLoreDrafts();
  let restored = 0;
  for (const [id, draft] of Object.entries(drafts)) {
    const field = document.getElementById(id);
    if (!field || !draft || typeof draft.value !== 'string') continue;
    for (const [selectId, chosen] of Object.entries(draft.where || {})) {
      const select = document.getElementById(selectId);
      if (!select || select.value === chosen) continue;
      if ([...(select.options || [])].some(option => option.value === chosen)) {
        select.value = chosen;
        if (selectId === 'le-rename-kind') populateLoreEditor();
        if (selectId === 'le-realm-select') fillRealmFields(true);
      }
    }
    field.value = draft.value;
    // Started from older lore than the world holds now: Save JSON warns.
    if (typeof draft.base === 'string') filled.set(id, { world: state.activeWorldId, value: draft.base });
    restored += 1;
  }
  return restored;
}

/* Apply a field's draft. What it holds now is what is being saved, so the
   saved world may fill it again; a save that fails leaves it the draft. */
async function applyField(field, save) {
  const before = filled.get(field.id);
  const sent = { world: state.activeWorldId, value: field.value };
  filled.set(field.id, sent);
  const saved = await save();
  if (!saved && filled.get(field.id) === sent) {
    if (before) filled.set(field.id, before); else filled.delete(field.id);
  }
  if (saved) settleLoreDrafts();
  return saved;
}

function populateLoreEditor() {
  const lore = leLore();
  const hasWorld = !!state.activeWorldId;
  const body = document.getElementById('lore-editor-body');
  const noWorld = document.getElementById('le-no-world');
  if (!body) return;
  if (noWorld) noWorld.style.display = hasWorld ? 'none' : 'block';
  body.querySelectorAll('input, select, textarea, button').forEach(el => {
    if (!el.hasAttribute('data-lore-presentation')) el.disabled = !hasWorld;
  });
  if (hasWorld) renderHistory();
  if (!hasWorld || !lore) return;

  fillField(document.getElementById('le-world-name'), lore.world_name || '');

  // Realm, culture and era names are lore, and lore can arrive from an
  // imported project backup. Every one of these option lists put that text
  // straight into markup, so a realm name containing an image error handler
  // ran as soon as
  // the Lore Editor was populated — before the author touched anything.
  const option = (value, label) =>
    `<option value="${escapeHtml(value)}">${escapeHtml(label)}</option>`;

  const kind = document.getElementById('le-rename-kind').value;
  const opts = leRenameOptions(kind);
  // The place chosen for a rename stays chosen: falling back to the first
  // in the list would send the typed name to another place.
  const renameTarget = document.getElementById('le-rename-target');
  const previousTarget = renameTarget.value;
  renameTarget.innerHTML = renameTargetMarkup(opts, option);
  if (opts.some(o => o.value === previousTarget)) renameTarget.value = previousTarget;
  if (kind === 'region' && !opts.length && typeof loadLandGazetteer === 'function') {
    // The gazetteer is loaded on demand; re-render once it has arrived,
    // and only then, so a world without regions does not loop.
    Promise.resolve(loadLandGazetteer()).then(() => {
      const select = document.getElementById('le-rename-kind');
      if (select && select.value === 'region' && leRenameOptions('region').length) {
        populateLoreEditor();
      }
    }).catch(() => {});
  }

  const realmSelect = document.getElementById('le-realm-select');
  const previousRealm = realmSelect.value;
  realmSelect.innerHTML =
    lore.realms.map(r => option(r.id || r.name,
      `${r.name} · ${r.presentation_tier === 'secondary' ? t('other polity') : t('full detail')}`)).join('');
  if (lore.realms.some(r => (r.id || r.name) === previousRealm)) realmSelect.value = previousRealm;
  fillRealmFields();

  fillField(document.getElementById('le-political-detail'),
    state.loreOverrides?.presentation?.political_detail || '');

  const eraSelect = document.getElementById('le-era-select');
  const previousEra = eraSelect.value;
  eraSelect.innerHTML =
    lore.timeline.map(e => option(e.era, e.era)).join('')
    + '<option value="__last__" data-i18n="(append to last era)">(append to last era)</option>';
  if ([...eraSelect.options].some(o => o.value === previousEra)) eraSelect.value = previousEra;
  renderLoreRecords();
  fillFaithTool();

  fillField(document.getElementById('le-json'), JSON.stringify(state.loreOverrides, null, 2));
  syncJsonApply();
  syncGeneratedLore();
  /* Realms & settlements is a line here and the control on the world
     dashboard (realms-control.js fills both). */
  globalThis.AtlasEditorBridge?.realms?.render?.();
}

/* Faiths of the realms: one faith given to many realms at once. A faith's
   followers are realms (the gazetteer, the codex and a town's temple read
   them), so ticking realms here, or clicking them on the World map, and
   applying writes the faith's followers; a realm ticked for this faith is
   taken off any other faith's list, since the tool says it follows this
   one. The ticks are the author's until applied: a redraw keeps them. */
let faithTicks = null;

function faithRows() {
  return (leLore()?.religions || []).filter(row => row && (row.id || row.name) && row.name);
}

const faithKey = row => String(row.id || row.name);

function faithRealmNames() {
  return [...new Set((leLore()?.realms || []).map(row => String(row?.name || '').trim()).filter(Boolean))]
    .sort((a, b) => a.localeCompare(b));
}

function chosenFaith() {
  const value = document.getElementById('le-faith-select')?.value;
  return faithRows().find(row => faithKey(row) === value) || null;
}

function fillFaithTool(force = false) {
  const select = document.getElementById('le-faith-select');
  const list = document.getElementById('le-faith-realms');
  if (!select || !list) return;
  const faiths = faithRows();
  const prior = select.value;
  select.innerHTML = faiths.map(row =>
    `<option value="${escapeHtml(faithKey(row))}">${escapeHtml(row.name)}</option>`).join('');
  if (faiths.some(row => faithKey(row) === prior)) select.value = prior;
  const faith = chosenFaith();
  if (force || !faithTicks || faithTicks.world !== state.activeWorldId || faithTicks.faith !== select.value) {
    faithTicks = { world: state.activeWorldId, faith: select.value, realms: new Set((faith?.followers || []).map(String)) };
  }
  const realms = faithRealmNames();
  list.innerHTML = realms.length ? realms.map(name =>
    `<label><input type="checkbox" data-faith-realm="${escapeHtml(name)}"${faithTicks.realms.has(name) ? ' checked' : ''}>${escapeHtml(name)}</label>`).join('')
    : `<p class="side-note">${escapeHtml(t('This world has no realms yet.'))}</p>`;
  const apply = document.getElementById('le-apply-faith');
  if (apply) apply.disabled = !faith || !state.activeWorldId;
}

function tickFaithRealm(name, on) {
  if (!faithTicks || !name) return;
  if (on) faithTicks.realms.add(name);
  else faithTicks.realms.delete(name);
}

/* A click on the World map while picking: the realm under it is ticked,
   or unticked when it already was. */
async function pickFaithRealm(point) {
  const worldId = state.activeWorldId;
  const faith = chosenFaith();
  if (!worldId || !faith || !point) return null;
  let name = '';
  try {
    const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/cell`
      + `?lat=${encodeURIComponent(point.lat)}&lon=${encodeURIComponent(point.lon)}`);
    const data = await response.json();
    if (response.ok) name = String(data?.civilization?.realm || '').trim();
  } catch (error) { name = ''; }
  if (state.activeWorldId !== worldId) return null;
  if (!name || !faithRealmNames().includes(name)) {
    announceInteraction('unavailable', t('No realm there'), t('Click inside a realm’s borders.'));
    return null;
  }
  const on = !faithTicks.realms.has(name);
  tickFaithRealm(name, on);
  fillFaithTool();
  announceInteraction('completed', on ? t('{realm} ticked', { realm: name }) : t('{realm} unticked', { realm: name }),
    t('Apply the faith in the Lore editor to save it.'));
  return name;
}

function setFaithPicking(on) {
  const button = document.getElementById('le-faith-pick');
  if (on) state.mapPickHandler = pickFaithRealm;
  else if (state.mapPickHandler === pickFaithRealm) state.mapPickHandler = null;
  button?.setAttribute('aria-pressed', on ? 'true' : 'false');
  if (on) {
    announceInteraction('completed', t('Picking realms on the map'),
      t('Click realms on the World map to tick or untick them, then come back and apply the faith.'));
  }
}

async function applyFaith(control) {
  const faith = chosenFaith();
  if (!faith || !faithTicks) return null;
  const chosen = faithRealmNames().filter(name => faithTicks.realms.has(name));
  state.loreOverrides.religions = state.loreOverrides.religions || {};
  const give = (row, followers) => {
    const key = faithKey(row);
    state.loreOverrides.religions[key] = { ...(state.loreOverrides.religions[key] || {}), followers };
  };
  give(faith, chosen);
  for (const other of faithRows()) {
    if (other === faith) continue;
    const before = (other.followers || []).map(String);
    const kept = before.filter(name => !faithTicks.realms.has(name));
    if (kept.length !== before.length) give(other, kept);
  }
  setFaithPicking(false);
  const saved = await saveLoreOverrides(t('the realms that follow {faith}', { faith: faith.name }), { control });
  if (saved) {
    announceInteraction('completed', t('{faith} applied', { faith: faith.name }),
      chosen.length === 1 ? t('1 realm follows it.') : t('{count} realms follow it.', { count: chosen.length }));
  }
  return saved;
}

/* The realm quick edit shows the chosen realm's motto and ruler as they
   stand, so an author edits them rather than typing blind over them; a
   field emptied on purpose clears it. Choosing another realm (`force`)
   hands both boxes to that realm. */
function chosenRealm() {
  const value = document.getElementById('le-realm-select')?.value;
  return (leLore()?.realms || []).find(row => (row.id || row.name) === value) || null;
}

function fillRealmFields(force = false) {
  const realm = chosenRealm();
  for (const [id, value] of [['le-realm-motto', realm?.motto], ['le-realm-ruler', realm?.ruler?.name]]) {
    if (force) filled.delete(id);
    fillField(document.getElementById(id), String(value || ''));
  }
}

/* The cards read applied lore, so saves, reopen and document Undo all show
   the same records. They never replace the authoring fields or their drafts. */
function renderLoreRecords() {
  const lore = leLore();
  if (!lore) return;
  const events = document.getElementById('le-events-list');
  const hooks = document.getElementById('le-hooks-list');
  const era = document.getElementById('le-era-select')?.value;
  const current = era === '__last__' ? lore.timeline?.at(-1) : lore.timeline?.find(e => e.era === era);
  const rows = current?.events || [];
  const tag = record => record.canon_status === 'author_canon' || record.author_fields?.length
    ? 'Your canon' : 'Suggested';
  // The author's own records can be taken out again; the world's cannot.
  const added = state.loreOverrides?.timeline?.append || [];
  const ownEvent = event => added.findIndex(row => String(row?.event ?? '') === String(event.event ?? '')
    && String(row?.year ?? '') === String(event.year ?? ''));
  const remove = (attr, index, label) => index < 0 ? ''
    : `<button type="button" class="btn btn-ghost btn-sm" ${attr}="${index}" aria-label="${escapeHtml(t('Remove {item}', { item: label }))}">${escapeHtml(say('Remove'))}</button>`;
  if (events) {
    document.getElementById('le-events-count').textContent = String(rows.length);
    events.innerHTML = rows.slice(-6).reverse().map(event => `<article class="lore-record-card">
      <header><span class="lore-record-date">${escapeHtml(event.year == null || event.year === '' ? t('Undated') : event.year)}</span><span class="side-note">${escapeHtml(tag(event))}</span>${
        remove('data-le-remove-event', ownEvent(event), event.year == null ? t('the event in an undated year') : t('the event in {year}', { year: event.year }))}</header>
      <p>${escapeHtml(event.event || '')}</p></article>`).join('')
      || '<p class="side-note" data-i18n="No events in this era yet.">No events in this era yet.</p>';
    if (rows.length > 6) events.innerHTML += '<p class="side-note" data-i18n="Showing the last six recorded events in this era.">Showing the last six recorded events in this era.</p>';
  }
  if (hooks) {
    const rows = lore.story_hooks || [];
    document.getElementById('le-hooks-count').textContent = String(rows.length);
    const ownHooks = state.loreOverrides?.story_hooks?.append || [];
    hooks.innerHTML = rows.slice(-6).reverse().map(hook => `<article class="lore-record-card">
      <header><h4>${escapeHtml(hook.title || t('Untitled hook'))}</h4><span class="lore-record-category">${escapeHtml(hook.category || t('Misc'))}</span>${
        remove('data-le-remove-hook', ownHooks.findIndex(row => String(row?.title ?? '') === String(hook.title ?? '')),
          t('the story hook {title}', { title: hook.title || '' }))}</header>
      ${hook.synopsis ? `<p>${escapeHtml(hook.synopsis)}</p>` : ''}</article>`).join('')
      || '<p class="side-note" data-i18n="No story hooks recorded yet.">No story hooks recorded yet.</p>';
    if (rows.length > 6) hooks.innerHTML += '<p class="side-note" data-i18n="Showing the last six recorded hooks.">Showing the last six recorded hooks.</p>';
  }
}

/* Generated lore: off for an author who brings their own. The switch is a
   saved setting and a story rebuild, so it goes through the job dock like
   any other rebuild; the author's own edits are applied again on top. */
let failedLoreChange = null;

function generatedLoreIsOff() {
  return leLore()?.generated_lore === 'none';
}

function syncGeneratedLore() {
  const button = document.getElementById('le-generated-lore-toggle');
  const note = document.getElementById('le-generated-lore-note');
  if (!button) return;
  const retry = failedLoreChange?.worldId === state.activeWorldId ? failedLoreChange : null;
  const off = retry ? retry.mode === 'suggestions' : generatedLoreIsOff();
  const label = off ? 'Suggest lore again' : 'Remove suggested lore';
  for (const control of [button, document.getElementById('btn-open-suggested-lore')]) {
    if (!control) continue;
    control.setAttribute?.('data-i18n', label);
    control.textContent = t(label);
  }
  if (note) {
    const scope = state.activeWorldData?.name || t('Your world');
    note.textContent = off
      ? t('No suggested lore; histories, faiths and hooks are yours to add.')
      : t('Removes suggested histories, faiths and hooks; names and your edits stay.');
    note.textContent = scope + ' · ' + note.textContent + ' ' + t('You can restore suggestions here after the story rebuild.');
    note.removeAttribute?.('data-i18n');
    const preview = document.getElementById('le-suggestions-preview');
    if (preview) {
      // Mirror world/lore.py without_suggestions for whole collections.
      const lore = leLore() || {};
      const counts = [['religions', 'Religions'], ['timeline', 'History'],
        ['story_hooks', 'Story hooks'], ['author_questions', 'Author questions']].map(([key, title]) =>
        [t(title), Array.isArray(lore[key]) ? lore[key].length : 0]).filter(([, count]) => count);
      preview.hidden = off || !counts.length;
      preview.textContent = t('Collections rebuilt from your edits') + ' · ' +
        counts.map(([title, count]) => title + ' (' + count + ')').join(' · ');
    }
  }
}

async function toggleGeneratedLore() {
  const worldId = state.activeWorldId;
  const status = document.getElementById('le-generated-lore-status');
  const button = document.getElementById('le-generated-lore-toggle');
  if (!worldId || !button || (state.isGenerating && state.activeJobId === worldId)) return;
  const retry = failedLoreChange?.worldId === worldId;
  const mode = retry ? failedLoreChange.mode : generatedLoreIsOff() ? 'suggestions' : 'none';
  button.disabled = true;
  if (status) status.textContent = t('Starting the story rebuild…');
  try {
    const response = await request(
      `/api/worlds/${encodeURIComponent(worldId)}/generated-lore`,
      { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mode, retry }) });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || t('the rebuild could not start'));
    if (status) {
      status.textContent = mode === 'none'
        ? t('Rebuilding the story without suggested lore. The terrain, climate and places stay as they are.')
        : t('Rebuilding the story with suggested lore.');
    }
    announceInteraction(status?.textContent || '');
    await followJob(worldId, {
      kind: 'lore',
      onComplete: async () => {
        if (state.activeWorldId !== worldId) return;
        failedLoreChange = null;
        if (status) status.textContent = '';
        await refreshWorldData({ redrawLabels: false });
      },
      onFailure: async job => {
        if (state.activeWorldId !== worldId) return;
        failedLoreChange = { worldId, mode };
        syncGeneratedLore();
        if (status) status.textContent = job.error || t('The story rebuild failed. You can try again.');
        await refreshWorldData({ redrawLabels: false });
      },
    });
  } catch (error) {
    if (status) status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

async function pullLore(worldId) {
  const res = await request(`/api/worlds/${worldId}/lore_overrides`);
  const data = await res.json();
  const held = state.loreSaved;
  if (!res.ok || state.activeWorldId !== worldId || held?.world !== worldId) return;
  const conflicts = [];
  const working = Helpers.mergeEdits(clone(held.overrides), clone(state.loreOverrides || {}),
    clone(data.overrides || {}), conflicts);
  // An unsaved edit on the same entry is left as it is; its save says so.
  if (conflicts.length) return;
  Helpers.adoptLoreOverrides(state, worldId, data);
  state.loreOverrides = working;
}

/* `redrawLabels: false` reads the world without starting a redraw: a save
   another window made (seen through a refused save) or a redraw's own
   completion. The window that saved the names draws them. */
async function refreshWorldData({ redrawLabels = true, reloadMapCatalog = true, labelJob, viewReady } = {}) {
  const worldId = state.activeWorldId;
  const saveAtStart = saveCount;
  const previousNames = state.activeWorldData?.summary?.names;
  const previousNamesRevision = state.activeWorldData?.names_revision;
  const previousLettering = state.activeWorldData?.manifest?.health?.labels_changed;
  const res = await request(`/api/worlds/${worldId}`);
  const world = await res.json();
  if (!res.ok) throw new Error(world.error || t('The saved world could not be read'));
  if (state.activeWorldId !== worldId) return;
  // A name lock, a nation's colour or a sync saved lore through its own
  // route: take that copy now, with any unsaved edit on top, so the next
  // canon edit is made from it rather than answered 409.
  if (world.lore_revision && state.loreSaved?.world === worldId
      && world.lore_revision !== state.loreSaved.revision) {
    await pullLore(worldId);
    if (state.activeWorldId !== worldId) return;
  }
  state.activeWorldData = world;
  if (world.names_revision !== previousNamesRevision) {
    document.dispatchEvent?.(new Event('cartovox:map-names-changed'));
    document.dispatchEvent?.(new Event('cartovox:lore-overlay-stale'));
  }
  elements.activeWorldTitle.textContent = world.name;
  updateActiveWorldBadge(world);
  // Region names live in the physiography report, so the Lands cache is
  // stale after any save.
  invalidateLands();
  // A refresh can land while the author is typing (a label redraw finishes
  // in the background); the pages it redraws keep their drafts, and this
  // keeps the author in the box they were typing in.
  Helpers.keepFocus(document, () => {
    renderActiveCodexView();
    renderWorldDashboard(world);
    populateLoreEditor();
  });
  viewReady?.();
  if (reloadMapCatalog) await context.loadMapCatalog?.();
  if (state.activeWorldId !== worldId || saveAtStart !== saveCount) return;
  if (labelJob === worldId) {
    await context.refreshAtlasLabels?.({ ownedWorldId: labelJob });
    return;
  }
  const lettering = world.manifest?.health;
  const notice = lettering?.atlas_label_notice;
  if (redrawLabels && notice?.key && lettering.labels_changed !== previousLettering) {
    announceInteraction('completed', t(notice.key, notice.values));
  }
  // All naming tools return here after saving. Start the existing cancellable
  // drawing job once for changed ink, not for ordinary prose saves or its own
  // completion refresh. Worlds with no drawn named sheets need no redraw.
  if (redrawLabels && previousNames && world.manifest?.health?.maps_stale
      && JSON.stringify(previousNames) !== JSON.stringify(world.summary?.names)
      && (world.summary?.atlas_plates || []).some(plate =>
        String(plate.variant || 'named') !== 'unlabelled'
          && String(plate.label_mode || 'full') !== 'none')) {
    await context.refreshAtlasLabels?.({reloadMapCatalog});
  }
}

/* A save made from an older copy than the one on disk -- another window, or
   a panel that saved since -- is answered 409. The edit is then rebuilt on
   the saved document (Helpers.rebaseLore) and saved again; when both changed
   the same entry, nothing is saved and the author is told, with a way to
   load the latest. Their edit stays in the editor. */
function showConflict(message, { translated = false } = {}) {
  const box = document.getElementById?.('le-conflict');
  const text = document.getElementById?.('le-conflict-text');
  if (text) {
    // A fixed message is its own catalogue key; a conflict names sections.
    if (translated) Helpers.setControlLabel(text, message);
    else {
      delete text.dataset?.i18n;
      text.textContent = message || '';
    }
  }
  box?.classList?.toggle('hidden', !message);
}

/* Said over the drafts put back on opening, beside Reload the latest lore. */
const KEPT_DRAFTS = 'Words you had not saved are back in their fields. Reload the latest lore to set them aside.';

/* A raw JSON draft is the whole document. Saved over lore that has changed
   since the draft was started -- a rename saved in another section, say --
   it would take that change back without a word. The draft began from what
   the editor last filled the box with (`filled`); when the saved lore has
   moved on from that, Save JSON says so and waits for a second, explicit
   click, or for Reload the latest lore to start the draft again. */
const STALE_JSON = 'Not saved: the lore has changed since this JSON was started, for example a rename was saved. '
  + 'Saving it as it is would take that change back. Reload the latest lore to start again from it, '
  + 'or press Save JSON anyway to save your JSON over it.';
let staleJsonWarned = null;

function savedLoreText() {
  return JSON.stringify(state.loreOverrides || emptyOverrides());
}

function jsonDraftIsStale() {
  const base = filled.get('le-json');
  if (!base || base.world !== state.activeWorldId) return false;
  try {
    return !Helpers.sameJson(JSON.parse(base.value), state.loreOverrides || emptyOverrides());
  } catch (_error) {
    return false;
  }
}

/* The button asks for the second click only while the warning it gave
   still stands: for this saved lore, and this draft's start. */
function syncJsonApply() {
  const button = document.getElementById('le-apply-json');
  if (!button) return;
  const armed = staleJsonWarned === savedLoreText() && jsonDraftIsStale();
  if (!armed) staleJsonWarned = null;
  Helpers.setControlLabel(button, armed ? 'Save JSON anyway' : 'Save JSON');
}

async function reloadLatest() {
  const status = document.getElementById('lore-editor-status');
  // Asking for the latest lore is the author setting their drafts aside.
  writeLoreDrafts({});
  Helpers.rowDrafts(state).clear();
  await loadLoreOverrides();
  await refreshWorldData();
  if (status && !status.dataset.unreadable) {
    status.textContent = t('reloaded the latest lore'); status.style.color = '';
  }
}

/* The PATCH confirms the saved canon. Keep the initiating control busy
   through the view refresh so the editor and redraw still settle in order. */
async function persist(control, saved = () => {}) {
  const worldId = state.activeWorldId;
  const status = document.getElementById('lore-editor-status');
  if (status) { status.textContent = t('Saving…'); status.style.color = ''; }
  const ticket = ++saveCount;
  writingCanon++;
  const resumeDrawing = context.pauseMapDrawing?.();
  const held = state.loreSaved?.world === worldId ? state.loreSaved : null;
  const mine = clone(state.loreOverrides || emptyOverrides());
  const current = () => ticket === saveCount
    && state.activeWorldId === (globalThis.AtlasWorldFolder?.current?.(worldId) || worldId);
  try {
    let result = null;
    await trackWork(async () => {
      result = await trackWork(() => Helpers.saveLoreOverrides({ fetch: request }, worldId, held?.revision, mine,
        Helpers.rebaseLore(held?.overrides || {}, mine), held?.overrides), {
        notice: { title: t('Still saving the canon edit'),
                  detail: t('The lore is being reapplied to the world; the map and Compendium refresh when it finishes.') },
      });
      if (!Helpers.adoptLoreOverrides(state, worldId, result)) return;
      saved(result);
      if (current()) showConflict(null);
      const said = result.merged ? t('saved & reapplied, with the changes made elsewhere kept')
        : t('saved & reapplied');
      const confirmSaved = () => {
        if (status && current()) {
          status.textContent = said;
          status.style.color = 'var(--ok)';
        }
      };
      try {
        // A canon save reports the server-owned redraw. Follow the job
        // on its current folder without asking for a second redraw.
        const labelJob = result.atlas_label_job;
        await refreshWorldData({
          redrawLabels: !labelJob && !result.folder?.moved_from,
          labelJob: current() ? labelJob : undefined,
          viewReady: confirmSaved,
        });
      } catch (error) {
        confirmSaved();
        if (current()) announceInteraction('failed', said, error.message);
      } finally {
        // Leave the durable result visible through refresh, then give it
        // the same reading time before returning to the resting line.
        schedule(() => {
          if (status && current() && status.textContent === said) {
            status.textContent = t('survives regeneration'); status.style.color = '';
          }
        }, 2500);
      }
    }, { control, notice: false });
    return result;
  } catch (e) {
    if (!current()) return null;
    const conflict = e instanceof Helpers.LoreConflict;
    if (conflict) {
      showConflict(e.message);
      announceInteraction('failed', t('The canon edit was not saved'), e.message);
    }
    if (status) {
      status.textContent = conflict ? t('not saved: changed elsewhere') : t('error: {message}', { message: e.message });
      status.style.color = 'var(--danger)';
    }
    return null;
  } finally {
    writingCanon--;
    resumeDrawing?.();
  }
}

/* Every canon edit saves the whole document through here, with the label
   its Undo will name. */
async function saveLoreOverrides(label = '', { record = true, control = null } = {}) {
  const world = state.activeWorldId;
  const saved = Boolean(await persist(control, result => {
    if (record) remember(label || t('the last canon edit'), result.overrides || state.loreOverrides, result.replaced);
    else history.saved = clone(result.overrides || state.loreOverrides);
  }));
  if (saved && state.activeWorldId === world) {
    globalThis.CartovoxRecords?.kept(document.getElementById('lore-editor'), world);
  }
  return saved;
}

/* A note is a durable operation, not a click on another editor's button.
   Keep the candidate out of shared state until the server acknowledges it;
   refreshing the Compendium here would destroy the inline draft and its status. */
async function saveNote(slug, text, { replaces } = {}) {
  const worldId = state.activeWorldId;
  if (!worldId || !String(slug || '').trim()) {
    return { ok: false, error: t('Open a world and give the note a title first.') };
  }
  // `replaces` is the saved text an answer form opened on ('' for none).
  // The note is written only over that text: over the saved copy held
  // here and, after a 409, over the server's own. A form opened on the
  // blank template before an answer arrived, or while another window
  // answered, would otherwise erase that answer.
  const guarded = replaces !== undefined;
  const check = doc => {
    const now = doc?.notes?.[slug];
    if (guarded && (typeof now === 'string' ? now : '') !== replaces) {
      throw new Error(t('An answer to this question was saved after this one opened. Copy your draft, then open the question again to read it.'));
    }
  };
  // Snapshot after earlier answers are acknowledged, so two open cards
  // cannot each replace the other's newly saved note with older state.
  while (pendingNoteSave) await pendingNoteSave;
  if (state.activeWorldId !== worldId) {
    return { ok: false, error: t('The active world changed. Return to that world and retry.') };
  }
  let finishSave;
  pendingNoteSave = new Promise(resolve => { finishSave = resolve; });
  try {
    // A note is one entry, so a save another window made first is no
    // conflict: the note goes on top of what is saved now.
    const held = state.loreSaved?.world === worldId ? state.loreSaved : null;
    if (guarded && !held) {
      return { ok: false, error: t('The saved answers are still being read. Try again in a moment.') };
    }
    const withNote = doc => {
      check(doc);
      return { ...doc, notes: { ...(doc.notes || {}), [slug]: text } };
    };
    const overrides = withNote(clone(held ? held.overrides : (state.loreOverrides || emptyOverrides())));
    const result = await Helpers.saveLoreOverrides({ fetch: request }, worldId, held?.revision, overrides,
      withNote, held?.overrides);
    if (state.activeWorldId === worldId) {
      if (!Helpers.adoptLoreOverrides(state, worldId, result)) state.loreOverrides = overrides;
      remember(t('the note “{title}”', { title: slug }), state.loreOverrides, result.replaced);
      Helpers.adoptWorldLore(state.activeWorldData, result);
      populateLoreEditor();
    }
    return { ok: true };
  } catch (error) {
    return { ok: false, error: error.message || t('The answer could not be saved.') };
  } finally {
    pendingNoteSave = null;
    finishSave();
  }
}

/* One rename from anywhere in the studio: the Lands pages call this so a
   hill renamed in the Compendium takes the same durable path as the editor. */
async function renameEntity(bucket, target, name, currentName = '') {
  const value = String(name || '').trim();
  if (!state.activeWorldId || !bucket || !target || !value) return false;
  if (!state.loreOverrides) await loadLoreOverrides();
  state.loreOverrides = state.loreOverrides || emptyOverrides();
  state.loreOverrides.renames = state.loreOverrides.renames || {};
  const renames = state.loreOverrides.renames[bucket] = state.loreOverrides.renames[bucket] || {};
  // Renaming a thing that was already renamed: the override keyed by its
  // generated identity is the one to update, not a second entry keyed by
  // a name the generated lore has never heard of.
  const current = String(currentName || '').trim();
  const earlier = current
    ? Object.keys(renames).find(key => String(renames[key]) === current) : undefined;
  renames[earlier !== undefined ? earlier : String(target)] = value;
  return saveLoreOverrides(t('renaming {old} to {name}', { old: current || target, name: value }));
}

/* Rename the open world, as "Rename the whole world" does, for the Library
   and the World overview's Rename (library.js renameWorld). */
async function renameWorld(name) {
  const value = String(name || '').trim();
  if (!state.activeWorldId || !value) return false;
  if (!state.loreOverrides) await loadLoreOverrides();
  state.loreOverrides = state.loreOverrides || emptyOverrides();
  state.loreOverrides.renames = state.loreOverrides.renames || {};
  state.loreOverrides.renames.world = value;
  const saved = await saveLoreOverrides(t('renaming the world to {name}', { name: value }));
  if (saved) populateLoreEditor();
  return saved;
}

/* Put the canon back as it was before the last edit, or forward again. The
   restore is itself a save of the whole document, so it survives
   regeneration exactly as the edit did. */
async function stepHistory(direction) {
  const from = direction === 'undo' ? history.undo : history.redo;
  const to = direction === 'undo' ? history.redo : history.undo;
  if (!from.length || history.world !== state.activeWorldId) return false;
  // Saving disables the button, and the last step leaves it so: the keyboard
  // stays on it, or goes on to its counterpart.
  const button = document.getElementById?.(direction === 'undo' ? 'le-undo' : 'le-redo');
  const other = document.getElementById?.(direction === 'undo' ? 'le-redo' : 'le-undo');
  const held = Boolean(button) && document.activeElement === button;
  const entry = from.pop();
  // Undo takes back this editor's edit, not what another panel or window
  // saved since: the step is rebuilt on the latest saved copy.
  const latest = state.loreSaved?.world === state.activeWorldId ? state.loreSaved.overrides : history.saved;
  const conflicts = [];
  state.loreOverrides = Helpers.mergeEdits(clone(history.saved), clone(entry.overrides), clone(latest), conflicts);
  if (conflicts.length) showConflict(new Helpers.LoreConflict(conflicts, latest).message);
  const result = conflicts.length ? null : await persist(
    document.getElementById?.(direction === 'undo' ? 'le-undo' : 'le-redo'),
    saved => { history.saved = clone(saved.overrides || state.loreOverrides); });
  if (!result) {
    from.push(entry);
    state.loreOverrides = clone(latest);
    renderHistory();
    return false;
  }
  to.push({ overrides: clone(result.replaced || latest), label: entry.label });
  renderHistory();
  await context.refreshLoreMap?.();
  const status = document.getElementById('lore-editor-status');
  if (status) status.textContent = direction === 'undo' ? t('undid {label}', { label: entry.label }) : t('redid {label}', { label: entry.label });
  if (held && (document.activeElement === document.body || document.activeElement === button)) {
    (button.disabled ? other : button)?.focus?.();
  }
  return true;
}

function setupLoreEditor() {
  if (initialized) return controller;
  const el = id => document.getElementById(id);
  if (!el('le-apply-world-name')) return controller;
  initialized = true;

  listen(el('le-rename-kind'), 'change', populateLoreEditor);
  listen(el('le-faith-select'), 'change', () => fillFaithTool(true));
  listen(el('le-faith-realms'), 'change', event => {
    const box = event?.target;
    if (box?.dataset?.faithRealm) tickFaithRealm(box.dataset.faithRealm, box.checked);
  });
  listen(el('le-faith-all'), 'click', () => {
    for (const name of faithRealmNames()) tickFaithRealm(name, true);
    fillFaithTool();
  });
  listen(el('le-faith-none'), 'click', () => {
    faithTicks?.realms.clear();
    fillFaithTool();
  });
  listen(el('le-faith-pick'), 'click', () => {
    setFaithPicking(state.mapPickHandler !== pickFaithRealm);
  });
  listen(el('le-apply-faith'), 'click', () => { applyFaith(el('le-apply-faith')); });
  listen(el('lore-editor-body'), 'input', event => { keepLoreDraft(event?.target); });
  listen(el('le-realm-select'), 'change', () => fillRealmFields(true));
  listen(el('le-generated-lore-toggle'), 'click', toggleGeneratedLore);
  listen(el('le-undo'), 'click', () => { stepHistory('undo'); });
  listen(el('le-redo'), 'click', () => { stepHistory('redo'); });
  listen(el('le-reload-latest'), 'click', () => { reloadLatest(); });

  listen(el('le-suggest-world-name'), 'click', () => {
    const world = state.activeWorldId;
    context.suggestDraftName?.({name: el('le-world-name').value || 'this world', kind: 'continent'}, candidate => {
      if (state.activeWorldId !== world) return;
      el('le-world-name').value = candidate.name;
      el('le-world-name').focus();
    });
  });

  listen(el('le-apply-world-name'), 'click', () => {
    const v = el('le-world-name').value.trim();
    if (!v) return;
    state.loreOverrides.renames = state.loreOverrides.renames || {};
    state.loreOverrides.renames.world = v;
    applyField(el('le-world-name'), () =>
      saveLoreOverrides(t('renaming the world to {name}', { name: v }), { control: el('le-apply-world-name') }));
  });

  listen(el('le-apply-rename'), 'click', () => {
    const kind = el('le-rename-kind').value;
    const target = el('le-rename-target').value;
    const nv = el('le-rename-new').value.trim();
    if (!target || !nv) return;
    if (renameSuggestion?.world === state.activeWorldId && renameSuggestion.kind === kind
        && renameSuggestion.target === target && renameSuggestion.name === nv && kind !== 'region'
        && renameSuggestion.entityId && context.keepSuggestedName) {
      context.keepSuggestedName(renameSuggestion);
      return;
    }
    state.loreOverrides.renames = state.loreOverrides.renames || {};
    const bucket = { city: 'cities', town: 'cities', realm: 'realms', culture: 'cultures',
      religion: 'religions', feature: 'features', region: 'regions' }[kind] || `${kind}s`;
    state.loreOverrides.renames[bucket] = state.loreOverrides.renames[bucket] || {};
    state.loreOverrides.renames[bucket][target] = nv;
    saveLoreOverrides(t('renaming {old} to {name}', { old: target, name: nv }), { control: el('le-apply-rename') })
      .then(saved => { if (saved) forgetLoreDrafts(['le-rename-new']); });
  });

  listen(el('le-suggest-name'), 'click', () => {
    const kind = el('le-rename-kind').value;
    const target = el('le-rename-target').value;
    const bucket = {city: 'cities', town: 'cities', realm: 'realms', culture: 'cultures',
      religion: 'religions', feature: 'features', region: 'regions'}[kind] || `${kind}s`;
    const name = String(el('le-rename-target').selectedOptions?.[0]?.textContent || '').replace(/ \([^)]*\)$/, '');
    const world = state.activeWorldId;
    const shown = context.suggestNames?.({bucket, target, name}, candidate => {
      if (state.activeWorldId !== world || el('le-rename-kind').value !== kind || el('le-rename-target').value !== target) return;
      el('le-rename-new').value = candidate.name;
      renameSuggestion = {...candidate, world, kind, target};
      el('le-rename-new').focus();
    });
    if (!shown) announceInteraction('unavailable', 'No tongue recorded for this name', 'You can still type your own name in the rename field.');
  });

  listen(el('le-apply-realm'), 'click', () => {
    const target = el('le-realm-select').value;
    const presentationTier = el('le-realm-presentation').value;
    const motto = el('le-realm-motto').value.trim();
    const ruler = el('le-realm-ruler').value.trim();
    const realm = chosenRealm();
    const mottoChanged = motto !== String(realm?.motto || '');
    const rulerChanged = ruler !== String(realm?.ruler?.name || '');
    if (!target || (!mottoChanged && !rulerChanged && !presentationTier)) return;
    state.loreOverrides.realms = state.loreOverrides.realms || {};
    const cur = state.loreOverrides.realms[target] || {};
    if (mottoChanged) cur.motto = motto;
    if (rulerChanged) cur.ruler = Object.assign({}, cur.ruler || {}, { name: ruler });
    if (presentationTier) cur.presentation_tier = presentationTier;
    state.loreOverrides.realms[target] = cur;
    saveLoreOverrides(t('the realm details for {realm}', { realm: target }), { control: el('le-apply-realm') })
      .then(saved => { if (saved) forgetLoreDrafts(['le-realm-motto', 'le-realm-ruler']); });
  });

  listen(el('le-apply-political-detail'), 'click', () => {
    const mode = el('le-political-detail').value;
    if (!mode) return;
    state.loreOverrides.presentation = state.loreOverrides.presentation || {};
    state.loreOverrides.presentation.political_detail = mode;
    applyField(el('le-political-detail'), () =>
      saveLoreOverrides(t('the political detail'), { control: el('le-apply-political-detail') }));
  });

  listen(el('le-era-select'), 'change', renderLoreRecords);
  /* Taking one of the author's own events or hooks out: a canon save Undo
     can take back, like adding it was. */
  listen(el('le-events-list'), 'click', event => {
    const button = event.target?.closest?.('[data-le-remove-event]');
    const rows = state.loreOverrides?.timeline?.append;
    const row = rows?.[Number(button?.dataset.leRemoveEvent)];
    if (!button || !row) return;
    rows.splice(rows.indexOf(row), 1);
    saveLoreOverrides(row.year != null && row.year !== ''
      ? t('removing the event in year {year}', { year: row.year }) : t('removing the event'), { control: button });
  });
  listen(el('le-hooks-list'), 'click', event => {
    const button = event.target?.closest?.('[data-le-remove-hook]');
    const rows = state.loreOverrides?.story_hooks?.append;
    const row = rows?.[Number(button?.dataset.leRemoveHook)];
    if (!button || !row) return;
    rows.splice(rows.indexOf(row), 1);
    saveLoreOverrides(t('removing the story hook “{title}”', { title: row.title || '' }), { control: button });
  });
  listen(el('le-apply-event'), 'click', () => {
    const eraVal = el('le-era-select').value;
    const year = el('le-event-year').value.trim();
    const text = el('le-event-text').value.trim();
    if (!year || !text) return;
    state.loreOverrides.timeline = state.loreOverrides.timeline || { append: [], eras: {} };
    state.loreOverrides.timeline.append = state.loreOverrides.timeline.append || [];
    state.loreOverrides.timeline.append.push({ era: eraVal === '__last__' ? null : eraVal, year: year, event: text });
    // Saved, the form is empty for the next one rather than ready to add
    // the same event twice; refused, it keeps what was typed.
    saveLoreOverrides(t('the event in year {year}', { year }), { control: el('le-apply-event') }).then(saved => {
      if (!saved) return;
      el('le-event-year').value = '';
      el('le-event-text').value = '';
      forgetLoreDrafts(['le-event-year', 'le-event-text']);
    });
  });

  listen(el('le-apply-hook'), 'click', () => {
    const title = el('le-hook-title').value.trim();
    if (!title) return;
    state.loreOverrides.story_hooks = state.loreOverrides.story_hooks || { append: [] };
    state.loreOverrides.story_hooks.append = state.loreOverrides.story_hooks.append || [];
    state.loreOverrides.story_hooks.append.push({
      title: title,
      category: el('le-hook-category').value.trim() || 'Misc',
      synopsis: el('le-hook-synopsis').value.trim(),
      factions_involved: null,
      key_location: null
    });
    saveLoreOverrides(t('the story hook “{title}”', { title }), { control: el('le-apply-hook') }).then(saved => {
      if (!saved) return;
      for (const id of ['le-hook-title', 'le-hook-category', 'le-hook-synopsis']) el(id).value = '';
      forgetLoreDrafts(['le-hook-title', 'le-hook-category', 'le-hook-synopsis']);
    });
  });

  listen(el('le-insert-name'), 'click', () => context.insertName?.(el('le-note-text'), 'this author note'));

  listen(el('le-apply-note'), 'click', async () => {
    const slug = el('le-note-slug').value.trim();
    const text = el('le-note-text').value;
    if (!slug) return;
    const button = el('le-apply-note');
    const status = el('lore-editor-status');
    button.disabled = true;
    status.textContent = t('Saving…');
    const result = await saveNote(slug, text);
    button.disabled = false;
    status.textContent = result.ok ? t('saved & reapplied') : t('Not saved: {message}', { message: result.error });
    if (result.ok) {
      forgetLoreDrafts(['le-note-slug', 'le-note-text']);
      renderActiveCodexView();
    }
  });

  listen(el('le-apply-json'), 'click', () => {
    try {
      const parsed = JSON.parse(el('le-json').value);
      if (jsonDraftIsStale() && staleJsonWarned !== savedLoreText()) {
        staleJsonWarned = savedLoreText();
        showConflict(STALE_JSON, { translated: true });
        syncJsonApply();
        const status = el('lore-editor-status');
        status.textContent = t('not saved: the lore changed since this JSON was started');
        status.style.color = 'var(--danger)';
        return;
      }
      staleJsonWarned = null;
      syncJsonApply();
      state.loreOverrides = parsed;
      applyField(el('le-json'), () =>
        saveLoreOverrides(t('the JSON edit'), { control: el('le-apply-json') }))
        .then(saved => { if (saved) forgetLoreDrafts(['le-json']); });
    } catch (e) {
      const status = el('lore-editor-status');
      status.textContent = t('invalid JSON: {message}', { message: e.message });
      status.style.color = 'var(--danger)';
    }
  });

  const btnHb = document.getElementById('btn-export-handbooks-zip');
  if (btnHb) {
    listen(btnHb, 'click', () => {
      if (!state.activeWorldId) return announceInteraction(
        'unavailable', 'Atlas plates need a saved world',
        'Open a committed world before viewing or creating its atlas plates.');
      // openExternal announces the download itself; the button only shows
      // that the plates are being drawn.
      return trackWork(() => openExternal(`/api/worlds/${state.activeWorldId}/handbooks/zip`, '_blank'),
        { control: btnHb, notice: false });
    });
  }

  loadLoreOverrides();
  return controller;
}

// ==========================================================================

    function dispose() {
      if (state.mapPickHandler === pickFaithRealm) state.mapPickHandler = null;
      while (ownedListeners.length) {
        const listener = ownedListeners.pop();
        listener.target.removeEventListener?.(
          listener.type, listener.handler, listener.options);
      }
      initialized = false;
    }

    const controller = Object.freeze({
      init: setupLoreEditor,
      render: populateLoreEditor,
      dispose,
      load: loadLoreOverrides,
      refreshWorldData,
      save: saveLoreOverrides,
      undo: () => stepHistory('undo'),
      redo: () => stepHistory('redo'),
      history: () => ({ undo: history.undo.map(row => row.label), redo: history.redo.map(row => row.label) }),
      saveNote,
      applyFaith,
      pickFaithRealm,
      tickFaithRealm,
      fillFaithTool,
      rename: renameEntity,
      renameWorld,
      emptyOverrides,
      renameOptions: leRenameOptions,
      renameTargetMarkup,
    });
    return controller;
  }

  return { create };
}));
