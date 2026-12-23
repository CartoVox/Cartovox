/* Write about a place without leaving the map: the drawer the lore card
   opens for a town or a place of power. Its boxes are the Describe
   everything sheet's for that kind (web/codex-bulk-describe.js), and what
   is kept is the same lore edit, so a line written here is the same line
   in the dossier, the Compendium and the sheet, and survives rebuilds. */
(function attachAtlasPlaceCanon(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasPlaceCanon = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function placeCanonModule() {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const SETTLEMENT_ID = /^[Cst][0-9]+$/;

  /* Which of the author's buckets a mapped feature is written in, and under
     what key, or null when the drawer has nothing for it. */
  function target(feature, lore) {
    if (!feature) return null;
    const id = String(feature.id || '');
    if (SETTLEMENT_ID.test(id)) return {bucket: 'settlements', key: id, kind: 'settlements'};
    if (feature.category === 'wonders') {
      const place = (lore?.places_of_power || []).find(row => row.id === id || row.name === feature.name);
      if (place) return {bucket: 'places_of_power', key: place.id || place.name, kind: 'places_of_power', entry: place};
    }
    return null;
  }

  /* The value a box starts with: the author's own, else what the lore says. */
  function current(overrides, lore, where, field) {
    const own = overrides?.[where.bucket]?.[where.key]?.[field];
    if (own !== undefined && own !== null) return String(own);
    if (where.bucket === 'settlements') {
      return String((lore?.settlements || []).find(row => row.id === where.key)?.[field] || '');
    }
    const value = where.entry?.[field];
    return value && typeof value === 'object' ? String(value.value ?? '') : String(value ?? '');
  }

  /* The author's bucket once these boxes are kept: a box left as the world
     wrote it is not an edit, and a settlement with nothing written is none. */
  function nextBucket(bucket, where, values, lore) {
    const out = {...(bucket || {})};
    const edit = {...(out[where.key] || {})};
    for (const [field, value] of Object.entries(values)) {
      const text = String(value || '').trim();
      const world = where.bucket === 'settlements' ? '' : current({}, lore, where, field).trim();
      if (text && text !== world) edit[field] = text; else delete edit[field];
    }
    if (Object.keys(edit).length) out[where.key] = edit; else delete out[where.key];
    return out;
  }

  function create(context) {
    const {document: doc, state, escapeHtml, save, load, fields, openDossier, nameByMeaning} = context;
    let open = null, status = '';
    /* What is written and not kept yet, by world and place: Escape, another
       place or a reload puts the drawer away, never the words. */
    const DRAFTS = 'cartovox:place-notes-unkept';
    const storage = doc.defaultView?.localStorage;
    let drafts = {};
    try { drafts = JSON.parse(storage?.getItem(DRAFTS) || '{}') || {}; } catch { drafts = {}; }
    const draftKey = where => `${state.activeWorldId || ''} ${where.bucket} ${where.key}`;
    function setDraft(where, values) {
      const lore = state.activeWorldData?.lore || null;
      const changed = values && Object.entries(values).some(([field, value]) =>
        value !== current(state.loreOverrides, lore, where, field));
      if (changed) drafts[draftKey(where)] = values; else delete drafts[draftKey(where)];
      try {
        if (Object.keys(drafts).length) storage?.setItem(DRAFTS, JSON.stringify(drafts));
        else storage?.removeItem(DRAFTS);
      } catch { /* a full or blocked store keeps it for this session */ }
    }
    const written = panel => Object.fromEntries([...panel.querySelectorAll('[data-canon-field]')]
      .map(box => [box.dataset.canonField, box.value]));
    const drawer = () => doc.getElementById('place-canon-drawer');

    function close() {
      open = null;
      drawer()?.classList.add('hidden');
    }

    async function show(feature) {
      const lore = state.activeWorldData?.lore || null;
      const where = target(feature, lore);
      if (!where) return false;
      // Every canon save is the whole document, which opening a world reads;
      // read it here too if it has not been, so this save drops nothing.
      if (!state.loreOverrides) await load?.();
      open = {feature, where};
      status = drafts[draftKey(where)] ? t('Not saved yet.') : '';
      render();
      return true;
    }

    function render() {
      const panel = drawer();
      if (!panel || !open) return;
      const lore = state.activeWorldData?.lore || null;
      const boxes = fields?.[open.where.kind] || [];
      const draft = drafts[draftKey(open.where)] || {};
      panel.innerHTML = `
        <div class="explorer-panel-head">
          <div><span class="eyebrow">${escapeHtml(open.where.kind === 'settlements' ? t('Write about this town') : t('Write about this place'))}</span>
            <strong>${escapeHtml(open.feature.name)}</strong></div>
          <button type="button" class="icon-btn" data-canon-close data-panel-close aria-label="Close place notes" data-i18n-attrs="aria-label">×</button>
        </div>
        <div class="place-canon-body">
          <p class="side-note" data-i18n="What you write here is canon: it is on the place’s dossier and Compendium page, and survives rebuilds.">What you write here is canon: it is on the place’s dossier and Compendium page, and survives rebuilds.</p>
          ${boxes.map(box => `<label class="travel-field"><span>${escapeHtml(t(box.label))}</span>
            <textarea rows="${box.lines || 2}" data-canon-field="${escapeHtml(box.key)}">${escapeHtml(draft[box.key] ?? current(state.loreOverrides, lore, open.where, box.key))}</textarea></label>`).join('')}
          <div class="btn-row">
            <button type="button" class="btn btn-primary btn-sm" data-canon-keep data-i18n="Keep it">Keep it</button>
            <button type="button" class="btn btn-ghost btn-sm" data-canon-dossier data-i18n="Open its dossier">Open its dossier</button>
            ${open.where.bucket === 'settlements' ? `<button type="button" class="btn btn-ghost btn-sm" data-dossier-edit="cities:${escapeHtml(open.where.key)}" data-section="written">${escapeHtml(t('Edit all fields'))}</button>` : ''}
            ${open.where.bucket === 'settlements' && nameByMeaning ? '<button type="button" class="btn btn-ghost btn-sm" data-canon-rename data-i18n="Name it by meaning">Name it by meaning</button>' : ''}
          </div>
          <p class="side-note" id="place-canon-status" role="status">${escapeHtml(status)}</p>
        </div>`;
      panel.classList.remove('hidden');
      panel.querySelector('textarea')?.focus();
    }

    async function keep() {
      if (!open) return;
      const panel = drawer();
      const values = written(panel), where = open.where;
      const lore = state.activeWorldData?.lore || null;
      state.loreOverrides = state.loreOverrides || {};
      state.loreOverrides[open.where.bucket] = nextBucket(state.loreOverrides[open.where.bucket], open.where, values, lore);
      const name = open.feature.name;
      status = t('Keeping…');
      render();
      const kept = await save(`what you wrote about ${name}`);
      if (kept) setDraft(where, null);
      status = kept ? t('Kept. {name}’s dossier and Compendium page say it now.', { name }) : t('Not kept; see the status above.');
      if (open) render();
    }

    doc.addEventListener('input', event => {
      const panel = drawer();
      if (!open || !panel?.contains(event.target) || !event.target.matches?.('[data-canon-field]')) return;
      setDraft(open.where, written(panel));
      const line = panel.querySelector('#place-canon-status');
      if (line) line.textContent = status = drafts[draftKey(open.where)] ? t('Not saved yet.') : '';
    });

    doc.addEventListener('click', event => {
      const panel = drawer();
      if (!panel || !panel.contains(event.target)) return;
      if (event.target.closest('[data-canon-close]')) close();
      else if (event.target.closest('[data-canon-keep]')) keep();
      else if (event.target.closest('[data-canon-rename]') && open) nameByMeaning?.(`cities:${open.where.key}`);
      else if (event.target.closest('[data-canon-dossier]') && open) {
        const id = open.where.bucket === 'settlements' ? `cities:${open.where.key}` : null;
        if (id) openDossier?.(id);
      }
    });

    return Object.freeze({show, close, render, isOpen: () => Boolean(open)});
  }

  return {create, target, current, nextBucket};
}));
