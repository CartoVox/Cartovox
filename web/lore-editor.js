(function attachAtlasLoreEditor(root, factory) {
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.AtlasLoreEditor = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function loreEditorModule() {
  'use strict';
  const Helpers = typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers;

  function create(context = {}) {
    const document = context.document || {};
    const state = context.state || {};
    const elements = context.elements || {};
    const request = context.fetch;
    const escapeHtml = context.escapeHtml || (value => String(value ?? ''));
    const updateActiveWorldBadge = context.updateActiveWorldBadge || (() => {});
    const renderActiveCodexView = context.renderActiveCodexView || (() => {});
    const renderWorldDashboard = context.renderWorldDashboard || (() => {});
    const announceInteraction = context.announceInteraction || (() => {});
    /* The job dock shows a rebuild's progress; the editor only starts it. */
    const followJob = context.followJob || (() => {});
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
    function remember(label, saved) {
      if (history.world !== state.activeWorldId) return;
      if (JSON.stringify(history.saved) !== JSON.stringify(saved)) {
        history.undo.push({ overrides: history.saved, label });
        if (history.undo.length > HISTORY_LIMIT) history.undo.shift();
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
        const text = stack.length ? `${verb} ${stack.at(-1).label}` : `Nothing to ${verb.toLowerCase()}`;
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
  if (!state.activeWorldId) { state.loreOverrides = emptyOverrides(); populateLoreEditor(); return; }
  const status = document.getElementById('lore-editor-status');
  try {
    const res = await request(`/api/worlds/${state.activeWorldId}/lore_overrides`);
    const data = await res.json();
    if (!res.ok) throw new Error(data.error || 'The canon edits could not be read');
    state.loreOverrides = data.overrides || emptyOverrides();
    resetHistory();
    if (status && status.dataset.unreadable) {
      status.textContent = ''; status.style.color = ''; delete status.dataset.unreadable;
    }
  } catch (e) {
    // An empty form over a file the server refused to read looks exactly
    // like erased edits. Say what happened; the server refuses saves too.
    state.loreOverrides = emptyOverrides();
    if (status) {
      status.textContent = 'error: ' + e.message;
      status.style.color = 'var(--danger)';
      status.dataset.unreadable = '1';
    }
  }
  populateLoreEditor();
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

function populateLoreEditor() {
  const lore = leLore();
  const hasWorld = !!state.activeWorldId;
  const body = document.getElementById('lore-editor-body');
  const noWorld = document.getElementById('le-no-world');
  if (!body) return;
  if (noWorld) noWorld.style.display = hasWorld ? 'none' : 'block';
  body.querySelectorAll('input, select, textarea, button').forEach(el => { el.disabled = !hasWorld; });
  if (hasWorld) renderHistory();
  if (!hasWorld || !lore) return;

  document.getElementById('le-world-name').value = lore.world_name || '';

  // Realm, culture and era names are lore, and lore can arrive from an
  // imported project backup. Every one of these option lists put that text
  // straight into markup, so a realm name containing an image error handler
  // ran as soon as
  // the Lore Editor was populated — before the author touched anything.
  const option = (value, label) =>
    `<option value="${escapeHtml(value)}">${escapeHtml(label)}</option>`;

  const kind = document.getElementById('le-rename-kind').value;
  const opts = leRenameOptions(kind);
  document.getElementById('le-rename-target').innerHTML = renameTargetMarkup(opts, option);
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

  document.getElementById('le-realm-select').innerHTML =
    lore.realms.map(r => option(r.id || r.name,
      `${r.name} · ${r.presentation_tier === 'secondary' ? 'other polity' : 'full detail'}`)).join('');

  const politicalDetail = document.getElementById('le-political-detail');
  if (politicalDetail) {
    politicalDetail.value = state.loreOverrides?.presentation?.political_detail || '';
  }

  document.getElementById('le-era-select').innerHTML =
    lore.timeline.map(e => option(e.era, e.era)).join('')
    + '<option value="__last__">(append to last era)</option>';

  document.getElementById('le-json').value = JSON.stringify(state.loreOverrides, null, 2);
  syncGeneratedLore();
  syncPeoples();
}

/* Generated lore: off for an author who brings their own. The switch is a
   saved setting and a story rebuild, so it goes through the job dock like
   any other rebuild; the author's own edits are applied again on top. */
function generatedLoreIsOff() {
  return leLore()?.generated_lore === 'none';
}

function syncGeneratedLore() {
  const button = document.getElementById('le-generated-lore-toggle');
  const note = document.getElementById('le-generated-lore-note');
  if (!button) return;
  const off = generatedLoreIsOff();
  button.textContent = off ? 'Suggest lore again' : 'Remove generated lore';
  if (note) {
    note.textContent = off
      ? 'This world writes no lore of its own: the histories, faiths, governments and story hooks are yours to add.'
      : 'The histories, faiths, governments, rulers, customs and story hooks CartoVox suggested. Names, capitals, territories and your own edits stay.';
  }
}

async function toggleGeneratedLore() {
  const worldId = state.activeWorldId;
  const status = document.getElementById('le-generated-lore-status');
  const button = document.getElementById('le-generated-lore-toggle');
  if (!worldId || !button) return;
  const mode = generatedLoreIsOff() ? 'suggestions' : 'none';
  button.disabled = true;
  if (status) status.textContent = 'Starting the story rebuild…';
  try {
    const response = await request(
      `/api/worlds/${encodeURIComponent(worldId)}/generated-lore`,
      { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mode }) });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'the rebuild could not start');
    if (status) {
      status.textContent = mode === 'none'
        ? 'Rebuilding the story without generated lore. The terrain, climate and places stay as they are.'
        : 'Rebuilding the story with suggested lore.';
    }
    announceInteraction(status?.textContent || '');
    followJob();
  } catch (error) {
    if (status) status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
}

/* Realms & settlements: which peoples a saved world has. Saved in the
   world's settings and applied by a rebuild that starts at the peoples when
   the world kept its ground (world/stage_checkpoint.py), so the terrain the
   author is looking at does not move. */
const peoplesState = { world: null, current: null, price: null, pending: null };

function peoplesChoice() {
  return {
    civilisation: document.getElementById('le-peoples-mode')?.value || 'full',
    build_realms: Boolean(document.getElementById('le-peoples-realms')?.checked),
  };
}

function peoplesCostText(price) {
  if (!price) return '';
  const seconds = Number(price.seconds);
  const about = Number.isFinite(seconds) && seconds > 0
    ? (seconds >= 90 ? `about ${Math.round(seconds / 60)} min` : `about ${seconds} s`) : '';
  return price.starts_at === 'peoples'
    ? `Rebuilds from the peoples onward${about ? `, ${about}` : ''}. Terrain, climate and rivers stay identical.`
    : `This world has no saved ground to start from (${price.reason || 'it was not kept'}), so the rebuild simulates the whole world${about ? `, ${about}` : ''}. Terrain comes out the same.`;
}

function renderPeoples() {
  const mode = document.getElementById('le-peoples-mode');
  const realms = document.getElementById('le-peoples-realms');
  const apply = document.getElementById('le-peoples-apply');
  const clear = document.getElementById('le-peoples-clear');
  const cost = document.getElementById('le-peoples-cost');
  if (!mode || !apply) return;
  const current = peoplesState.current;
  const choice = peoplesChoice();
  const changed = Boolean(current) && (choice.civilisation !== current.civilisation
    || choice.build_realms !== current.build_realms);
  apply.disabled = !changed || Boolean(peoplesState.pending);
  if (realms) realms.disabled = choice.civilisation === 'none';
  if (clear) {
    clear.disabled = Boolean(peoplesState.pending) || !current
      || current.civilisation !== 'full';
  }
  if (cost) cost.textContent = peoplesCostText(peoplesState.price);
}

async function syncPeoples() {
  const worldId = state.activeWorldId;
  if (!worldId || !document.getElementById('le-peoples-mode')) return;
  if (peoplesState.world === worldId && peoplesState.current) {
    renderPeoples();
    return;
  }
  peoplesState.world = worldId;
  peoplesState.current = null;
  peoplesState.price = null;
  try {
    const response = await request(
      `/api/worlds/${encodeURIComponent(worldId)}/civilisation`,
      { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ preview: true }) });
    const data = await response.json();
    if (!response.ok || peoplesState.world !== worldId) return;
    peoplesState.current = data.current;
    peoplesState.price = data.price;
    const mode = document.getElementById('le-peoples-mode');
    const realms = document.getElementById('le-peoples-realms');
    if (mode) mode.value = data.current.civilisation;
    if (realms) realms.checked = Boolean(data.current.build_realms);
  } catch (_error) {
    /* The control stays usable; only the price is missing. */
  }
  renderPeoples();
}

async function applyPeoples(options = {}) {
  const worldId = state.activeWorldId;
  const status = document.getElementById('le-peoples-status');
  if (!worldId || peoplesState.pending) return;
  const body = options.clear
    ? { civilisation: 'authored', clear: true }
    : peoplesChoice();
  peoplesState.pending = worldId;
  renderPeoples();
  if (status) status.textContent = 'Starting the rebuild of the peoples…';
  try {
    const response = await request(
      `/api/worlds/${encodeURIComponent(worldId)}/civilisation`,
      { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body) });
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || 'the rebuild could not start');
    peoplesState.current = { civilisation: data.civilisation, build_realms: data.build_realms };
    const mode = document.getElementById('le-peoples-mode');
    if (mode) mode.value = data.civilisation;
    if (status) status.textContent = `${data.label}. ${peoplesCostText(data.price)}`;
    announceInteraction(status?.textContent || '');
    followJob();
  } catch (error) {
    if (status) status.textContent = error.message;
  } finally {
    peoplesState.pending = null;
    /* Read afresh after the rebuild: the price changes with the world. */
    peoplesState.world = null;
    renderPeoples();
  }
}

async function refreshWorldData() {
  const res = await request(`/api/worlds/${state.activeWorldId}`);
  const world = await res.json();
  state.activeWorldData = world;
  elements.activeWorldTitle.textContent = world.name;
  updateActiveWorldBadge(world);
  // Region names live in the physiography report, so the Lands cache is
  // stale after any save.
  invalidateLands();
  renderActiveCodexView();
  renderWorldDashboard(world);
  populateLoreEditor();
}

/* `control` is the button that asked; it shows the save working until the
   world has reapplied the edit, which on a large world takes a while. */
async function saveLoreOverrides(label = 'the last canon edit', { record = true, control = null } = {}) {
  const status = document.getElementById('lore-editor-status');
  if (status) { status.textContent = 'Saving…'; status.style.color = ''; }
  try {
    await trackWork(async () => {
      const res = await request(`/api/worlds/${state.activeWorldId}/lore_overrides`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ overrides: state.loreOverrides })
      });
      const result = await res.json();
      if (!res.ok) throw new Error(result.error || 'The canon edit could not be saved');
      if (record) remember(label, result.overrides || state.loreOverrides);
      else history.saved = clone(result.overrides || state.loreOverrides);
      await refreshWorldData();
    }, {
      control, working: 'Saving…',
      notice: { title: 'Still saving the canon edit',
                detail: 'The lore is being reapplied to the world; the map and codex refresh when it finishes.' },
    });
    if (status) {
      status.textContent = 'saved & reapplied';
      status.style.color = 'var(--ok)';
      schedule(() => { status.textContent = 'survives regeneration'; status.style.color = ''; }, 2500);
    }
    return true;
  } catch (e) {
    if (status) {
      status.textContent = 'error: ' + e.message;
      status.style.color = 'var(--danger)';
    }
    return false;
  }
}

/* A note is a durable operation, not a click on another editor's button.
   Keep the candidate out of shared state until the server acknowledges it;
   refreshing the Codex here would destroy the inline draft and its status. */
async function saveNote(slug, text) {
  const worldId = state.activeWorldId;
  if (!worldId || !String(slug || '').trim()) {
    return { ok: false, error: 'Open a world and give the note a title first.' };
  }
  // Snapshot after earlier answers are acknowledged, so two open cards
  // cannot each replace the other's newly saved note with older state.
  while (pendingNoteSave) await pendingNoteSave;
  if (state.activeWorldId !== worldId) {
    return { ok: false, error: 'The active world changed. Return to that world and retry.' };
  }
  let finishSave;
  pendingNoteSave = new Promise(resolve => { finishSave = resolve; });
  try {
    const overrides = JSON.parse(JSON.stringify(state.loreOverrides || emptyOverrides()));
    overrides.notes = { ...(overrides.notes || {}), [slug]: text };
    const res = await request(`/api/worlds/${worldId}/lore_overrides`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ overrides }),
    });
    const result = await res.json();
    if (!res.ok) throw new Error(result.error || 'The answer could not be saved.');
    if (state.activeWorldId === worldId) {
      state.loreOverrides = result.overrides || overrides;
      remember(`the note “${slug}”`, state.loreOverrides);
      if (state.activeWorldData && result.lore) state.activeWorldData.lore = result.lore;
      populateLoreEditor();
    }
    return { ok: true };
  } catch (error) {
    return { ok: false, error: error.message || 'The answer could not be saved.' };
  } finally {
    pendingNoteSave = null;
    finishSave();
  }
}

/* One rename from anywhere in the studio: the Lands pages call this so a
   hill renamed in the Codex takes the same durable path as the editor. */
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
  return saveLoreOverrides(`renaming ${current || target} to ${value}`);
}

/* Put the canon back as it was before the last edit, or forward again. The
   restore is itself a save of the whole document, so it survives
   regeneration exactly as the edit did. */
async function stepHistory(direction) {
  const from = direction === 'undo' ? history.undo : history.redo;
  const to = direction === 'undo' ? history.redo : history.undo;
  if (!from.length || history.world !== state.activeWorldId) return false;
  const entry = from.pop();
  const current = { overrides: clone(history.saved), label: entry.label };
  state.loreOverrides = clone(entry.overrides);
  const ok = await saveLoreOverrides(entry.label, {
    record: false, control: document.getElementById?.(direction === 'undo' ? 'le-undo' : 'le-redo') });
  if (!ok) {
    from.push(entry);
    state.loreOverrides = clone(current.overrides);
    renderHistory();
    return false;
  }
  to.push(current);
  renderHistory();
  const status = document.getElementById('lore-editor-status');
  if (status) status.textContent = `${direction === 'undo' ? 'undid' : 'redid'} ${entry.label}`;
  return true;
}

function setupLoreEditor() {
  if (initialized) return controller;
  const el = id => document.getElementById(id);
  if (!el('le-apply-world-name')) return controller;
  initialized = true;

  listen(el('le-rename-kind'), 'change', populateLoreEditor);
  listen(el('le-generated-lore-toggle'), 'click', toggleGeneratedLore);
  listen(el('le-peoples-mode'), 'change', renderPeoples);
  listen(el('le-peoples-realms'), 'change', renderPeoples);
  listen(el('le-peoples-apply'), 'click', () => applyPeoples());
  listen(el('le-peoples-clear'), 'click', () => applyPeoples({ clear: true }));
  listen(el('le-undo'), 'click', () => { stepHistory('undo'); });
  listen(el('le-redo'), 'click', () => { stepHistory('redo'); });

  listen(el('le-apply-world-name'), 'click', () => {
    const v = el('le-world-name').value.trim();
    if (!v) return;
    state.loreOverrides.renames = state.loreOverrides.renames || {};
    state.loreOverrides.renames.world = v;
    saveLoreOverrides(`renaming the world to ${v}`, { control: el('le-apply-world-name') });
  });

  listen(el('le-apply-rename'), 'click', () => {
    const kind = el('le-rename-kind').value;
    const target = el('le-rename-target').value;
    const nv = el('le-rename-new').value.trim();
    if (!target || !nv) return;
    state.loreOverrides.renames = state.loreOverrides.renames || {};
    const bucket = { city: 'cities', town: 'cities', realm: 'realms', culture: 'cultures',
      religion: 'religions', feature: 'features', region: 'regions' }[kind] || `${kind}s`;
    state.loreOverrides.renames[bucket] = state.loreOverrides.renames[bucket] || {};
    state.loreOverrides.renames[bucket][target] = nv;
    saveLoreOverrides(`renaming ${target} to ${nv}`, { control: el('le-apply-rename') });
  });

  listen(el('le-apply-realm'), 'click', () => {
    const target = el('le-realm-select').value;
    const presentationTier = el('le-realm-presentation').value;
    const motto = el('le-realm-motto').value.trim();
    const ruler = el('le-realm-ruler').value.trim();
    if (!target || (!motto && !ruler && !presentationTier)) return;
    state.loreOverrides.realms = state.loreOverrides.realms || {};
    const cur = state.loreOverrides.realms[target] || {};
    if (motto) cur.motto = motto;
    if (ruler) cur.ruler = Object.assign({}, cur.ruler || {}, { name: ruler });
    if (presentationTier) cur.presentation_tier = presentationTier;
    state.loreOverrides.realms[target] = cur;
    saveLoreOverrides(`the realm details for ${target}`, { control: el('le-apply-realm') });
  });

  listen(el('le-apply-political-detail'), 'click', () => {
    const mode = el('le-political-detail').value;
    if (!mode) return;
    state.loreOverrides.presentation = state.loreOverrides.presentation || {};
    state.loreOverrides.presentation.political_detail = mode;
    saveLoreOverrides('the political detail', { control: el('le-apply-political-detail') });
  });

  listen(el('le-apply-event'), 'click', () => {
    const eraVal = el('le-era-select').value;
    const year = el('le-event-year').value.trim();
    const text = el('le-event-text').value.trim();
    if (!year || !text) return;
    state.loreOverrides.timeline = state.loreOverrides.timeline || { append: [], eras: {} };
    state.loreOverrides.timeline.append = state.loreOverrides.timeline.append || [];
    state.loreOverrides.timeline.append.push({ era: eraVal === '__last__' ? null : eraVal, year: year, event: text });
    saveLoreOverrides(`the event in year ${year}`, { control: el('le-apply-event') });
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
    saveLoreOverrides(`the story hook “${title}”`, { control: el('le-apply-hook') });
  });

  listen(el('le-apply-note'), 'click', async () => {
    const slug = el('le-note-slug').value.trim();
    const text = el('le-note-text').value;
    if (!slug) return;
    const button = el('le-apply-note');
    const status = el('lore-editor-status');
    button.disabled = true;
    status.textContent = 'Saving…';
    const result = await saveNote(slug, text);
    button.disabled = false;
    status.textContent = result.ok ? 'saved & reapplied' : `Not saved: ${result.error}`;
    if (result.ok) renderActiveCodexView();
  });

  listen(el('le-apply-json'), 'click', () => {
    try {
      const parsed = JSON.parse(el('le-json').value);
      state.loreOverrides = parsed;
      saveLoreOverrides('the JSON edit', { control: el('le-apply-json') });
    } catch (e) {
      const status = el('lore-editor-status');
      status.textContent = 'invalid JSON: ' + e.message;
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
      rename: renameEntity,
      emptyOverrides,
      renameOptions: leRenameOptions,
      renameTargetMarkup,
    });
    return controller;
  }

  return { create };
}));
