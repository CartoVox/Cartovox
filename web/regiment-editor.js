/* The armies of the realm chosen in the lore editor (world/regiments.py):
   each regiment's and fleet's name, station, strength and notes; raising new
   ones and disbanding old. The world's own are suggestions sized from the
   shared reference population; every change is a lore edit (regiments.edits,
   .added, .removed), so it survives rebuilds and undo. */
(function attachAtlasRegimentEditor(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasRegimentEditor = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function regimentEditorModule() {
  'use strict';

  const Formatting = typeof module !== 'undefined' && module.exports
    ? require('./formatting.js') : globalThis.AtlasFormatting;
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const UNITS = {army: [['infantry', 'foot'], ['archers', 'archers'], ['cavalry', 'horse'], ['siege', 'siege']],
    fleet: [['warships', 'warships'], ['transports', 'transports'], ['crew', 'crew'], ['marines', 'marines']]};

  const blank = current => ({edits: {...(current?.edits || {})}, added: [...(current?.added || [])],
    removed: [...(current?.removed || [])]});

  /* The author's armies once these rows are kept as shown. A world regiment
     keeps only what differs from the world's; one the author raised is kept
     whole; a disbanded world regiment is listed as removed. */
  function nextOverrides(current, rows) {
    const out = blank(current);
    for (const row of rows) {
      if (row.added) {
        out.added = out.added.filter(item => item.id !== row.id);
        if (!row.removed) out.added.push({id: row.id, realm_id: row.realm_id, kind: row.kind, name: row.name.trim(),
          station: row.station, units: row.units, notes: row.notes.trim()});
        continue;
      }
      if (row.removed) {
        if (!out.removed.includes(row.id)) out.removed.push(row.id);
        delete out.edits[row.id];
        continue;
      }
      out.removed = out.removed.filter(id => id !== row.id);
      const edit = {};
      if (row.name.trim() && row.name.trim() !== row.generated) edit.name = row.name.trim();
      if (row.station && row.station !== row.was.station) edit.station = row.station;
      const units = Object.fromEntries(Object.entries(row.units).filter(([arm, count]) => count !== row.was.units[arm]));
      if (Object.keys(units).length) edit.units = units;
      if (row.notes.trim()) edit.notes = row.notes.trim();
      if (Object.keys(edit).length) out.edits[row.id] = edit; else delete out.edits[row.id];
    }
    return out;
  }

  /* The author's armies with this realm's changes taken out. */
  function withoutRealm(current, realmId, worldIds) {
    const drop = new Set(worldIds.map(String));
    return {edits: Object.fromEntries(Object.entries(current?.edits || {}).filter(([id]) => !drop.has(id))),
      added: (current?.added || []).filter(item => String(item.realm_id) !== String(realmId)),
      removed: (current?.removed || []).filter(id => !drop.has(id))};
  }

  function create({document: doc, state, escapeHtml, save, changed: onChanged = () => {}}) {
    const node = id => doc.getElementById(id);
    const drafts = globalThis.AtlasHelpers?.rowDrafts?.(state);
    let mounted = false;
    let raised = 0;
    const lore = () => state.activeWorldData?.lore || null;
    const status = (text, values) => { const line = node('le-regiments-status'); if (line) line.textContent = t(text, values); };

    const unkept = () => { node('le-regiments-keep').disabled = false; status('Not kept yet.'); };
    const disband = (item, gone) => {
      item.dataset.removed = String(gone);
      item.querySelector('[data-regiment-remove]').textContent = gone ? t('Keep it') : t('Disband');
    };

    function mount() {
      if (mounted) return true;
      const anchor = node('le-provinces') || node('le-diplomacy') || node('le-realm-select')?.closest('.le-group');
      if (!anchor) return false;
      mounted = true;
      const group = doc.createElement('div');
      group.className = 'le-group le-regiments';
      group.id = 'le-regiments';
      group.innerHTML = `
        <label data-i18n="Armies of the chosen realm">Armies of the chosen realm</label>
        <p id="le-regiments-budget" class="side-note" data-no-hints></p>
        <details data-no-hints><summary data-i18n="How this suggestion is sized">How this suggestion is sized</summary>
          <p id="le-regiments-evidence" class="side-note"></p></details>
        <div id="le-regiments-rows" class="le-regiments-rows"></div>
        <div class="btn-row">
          <button type="button" class="btn btn-ghost btn-sm" data-dossier-edit="" data-section="armies" data-i18n="Edit all fields">Edit all fields</button>
          <button type="button" id="le-regiments-raise" class="btn btn-ghost btn-sm" data-i18n="Raise a regiment">Raise a regiment</button>
          <button type="button" id="le-regiments-raise-fleet" class="btn btn-ghost btn-sm" data-i18n="Raise a fleet">Raise a fleet</button>
        </div>
        <div class="lore-section-footer">
          <div class="btn-row">
            <button type="button" id="le-regiments-keep" class="btn btn-primary btn-sm" disabled data-i18n="Keep these armies">Keep these armies</button>
            <button type="button" id="le-regiments-world" class="btn btn-ghost btn-sm" data-i18n="Use the world&#x27;s armies">Use the world's armies</button>
          </div>
          <p id="le-regiments-status" class="side-note" role="status"></p>
        </div>`;
      anchor.after(group);
      const changed = event => { drafts?.note(event?.target); unkept(); };
      group.addEventListener('input', changed);
      group.addEventListener('change', changed);
      group.addEventListener('click', event => {
        const remove = event.target.closest('[data-regiment-remove]');
        if (!remove) return;
        const item = remove.closest('.le-regiment');
        const gone = item.dataset.removed !== 'true';
        disband(item, gone);
        drafts?.put(`${item.dataset.draftRow}/removed`, gone || undefined);
        changed();
      });
      node('le-realm-select').addEventListener('change', render);
      node('le-regiments-raise').addEventListener('click', () => raise('army'));
      node('le-regiments-raise-fleet').addEventListener('click', () => raise('fleet'));
      node('le-regiments-keep').addEventListener('click', keep);
      node('le-regiments-world').addEventListener('click', useWorlds);
      new MutationObserver(render).observe(node('le-realm-select'), {childList: true});
      return true;
    }

    const chosen = () => {
      const value = node('le-realm-select')?.value;
      return (lore()?.realms || []).find(row => row.id === value || row.name === value) || null;
    };
    const regimentsOf = realm => (lore()?.regiments || []).filter(row => realm && row.realm_id === realm.id);
    const placesOf = realm => (lore()?.realm_settlements || {})[realm?.id] || [];

    function rowMarkup(row, places, added) {
      const units = UNITS[row.kind] || UNITS.army;
      const options = places.some(place => place.id === row.station) ? places
        : [{id: row.station, name: row.station_name || row.station}, ...places];
      return `<div class="le-regiment" data-regiment="${escapeHtml(row.id)}" data-draft-row="regiment:${escapeHtml(row.id)}" data-kind="${escapeHtml(row.kind)}"
                   data-generated="${escapeHtml(row.generated_name || '')}" data-was-station="${escapeHtml(row.station || '')}"
                   data-added="${added ? 'true' : 'false'}" data-removed="false">
        <div class="le-regiment-head">
          <span class="le-regiment-kind">${escapeHtml(row.kind === 'fleet' ? t('Fleet') : t('Regiment'))}</span>
          ${row.authored ? '<span class="le-regiment-meta" data-i18n="Your canon">Your canon</span>' : '<span class="le-regiment-meta" data-i18n="Suggested">Suggested</span>'}
          <button type="button" class="btn btn-ghost btn-sm" data-regiment-remove data-i18n="Disband">Disband</button>
        </div>
        <label class="lore-card-name">${escapeHtml(row.kind === 'fleet' ? t('Fleet name') : t('Regiment name'))}
          <input type="text" maxlength="120" data-draft="name" data-regiment-name value="${escapeHtml(row.name)}" aria-label="${escapeHtml(t('Name of {name}', {name: row.name}))}"></label>
        <label class="le-regiment-station">${escapeHtml(row.kind === 'fleet' ? t('Harbour') : t('Stationed at'))}
          <select data-draft="station" data-regiment-station aria-label="${escapeHtml(t('Where {name} is stationed', {name: row.name}))}">${options.map(place =>
            `<option value="${escapeHtml(place.id)}"${place.id === row.station ? ' selected' : ''}>${escapeHtml(place.name)}</option>`).join('')}</select></label>
        <div class="le-regiment-units">${units.map(([arm, word]) =>
          `<label>${escapeHtml(t(word))} <input type="number" min="0" step="1" data-draft="${arm}" data-unit="${arm}" data-was="${arm === 'crew' && row.units?.crew == null ? '' : Number(row.units?.[arm] || 0)}"
                   value="${arm === 'crew' && row.units?.crew == null ? '' : Number(row.units?.[arm] || 0)}" placeholder="Unrecorded" aria-label="${escapeHtml(t('{arm} in {name}', {arm: t(word), name: row.name}))}" data-i18n-attrs="placeholder"></label>`).join('')}</div>
        <label data-i18n="Notes">Notes<textarea rows="2" maxlength="2000" data-draft="notes" data-regiment-notes aria-label="${escapeHtml(t('Notes on {name}', {name: row.name}))}"
                  placeholder="Its colours, its captain, what it is known for" data-i18n-attrs="placeholder">${escapeHtml(row.notes || '')}</textarea></label>
      </div>`;
    }

    function render() {
      if (!mount()) return;
      const realm = chosen(), rows = node('le-regiments-rows');
      node('le-regiments-keep').disabled = true;
      const regiments = regimentsOf(realm);
      const basis = lore()?.military_reference?.realms?.[realm?.id];
      node('le-regiments-budget').textContent = basis
        ? t('Suggested budget: {count} people, including crews. Your changes can exceed this.', {count: Formatting.number(basis.personnel_budget)})
        : t('Legacy suggestions; population budget and some fleet crews may be unrecorded.');
      node('le-regiments-evidence').textContent = basis?.explanation || t('No saved population basis. Rebuild the world to create a new reference; your canon is preserved.');
      node('le-regiments-world').disabled = !regiments.some(row => row.authored)
        && !(state.loreOverrides?.regiments?.removed || []).length;
      node('le-regiments-raise').disabled = node('le-regiments-raise-fleet').disabled = !realm || !placesOf(realm).length;
      if (!realm) { rows.innerHTML = ''; return; }
      if (lore() && !Array.isArray(lore().regiments)) {
        // A world saved before armies existed raises them with its provinces.
        rows.innerHTML = '<p class="side-note le-regiments-none" data-i18n="No armies until the world has provinces.">No armies until the world has provinces.</p>';
        node('le-regiments-raise').disabled = node('le-regiments-raise-fleet').disabled = true;
        return;
      }
      const added = new Set((state.loreOverrides?.regiments?.added || []).map(item => item.id));
      rows.innerHTML = regiments.length
        ? regiments.map(row => rowMarkup(row, placesOf(realm), added.has(row.id))).join('')
        : `<p class="side-note le-regiments-none">${escapeHtml(t('{name} keeps no regiments. Raise one.', {name: realm.name}))}</p>`;
      const waiting = (drafts?.get(`raised:${realm.id}`) || []).filter(row => !regiments.some(kept => kept.id === row.id));
      for (const row of waiting) showRaised(row, placesOf(realm));
      let gone = false;
      for (const item of rows.querySelectorAll('.le-regiment')) {
        if (drafts?.get(`${item.dataset.draftRow}/removed`)) { disband(item, true); gone = true; }
      }
      if (drafts?.restore(rows) || waiting.length || gone) unkept();
    }

    function showRaised(row, places) {
      node('le-regiments-rows').querySelector('.le-regiments-none')?.remove();
      node('le-regiments-rows').insertAdjacentHTML('beforeend', rowMarkup(row, places, true));
    }

    function raise(kind) {
      const realm = chosen(), places = placesOf(realm);
      if (!realm || !places.length) return;
      raised += 1;
      const id = `regiment_author_${Date.now().toString(36)}${raised}`;
      const units = kind === 'fleet' ? {warships: 4, transports: 2, crew: 460, marines: 340} : {infantry: 600, archers: 200, cavalry: 150, siege: 20};
      const station = places.find(place => place.name === realm.capital) || places[0];
      const row = {
        id, kind, name: kind === 'fleet' ? `The ${station.name} Squadron` : `The ${station.name} Company`,
        station: station.id, station_name: station.name, units, notes: '', authored: true,
      };
      showRaised(row, places);
      drafts?.put(`raised:${realm.id}`, [...(drafts.get(`raised:${realm.id}`) || []), row]);
      unkept();
    }

    function readRows(realm) {
      return [...node('le-regiments-rows').querySelectorAll('.le-regiment')].map(item => ({
        id: item.dataset.regiment,
        realm_id: realm.id,
        kind: item.dataset.kind,
        added: item.dataset.added === 'true',
        removed: item.dataset.removed === 'true',
        generated: item.dataset.generated,
        name: item.querySelector('[data-regiment-name]').value,
        station: item.querySelector('[data-regiment-station]').value,
        notes: item.querySelector('[data-regiment-notes]').value,
        units: Object.fromEntries([...item.querySelectorAll('[data-unit]')].filter(input => input.value !== '').map(input =>
          [input.dataset.unit, Math.max(0, Math.round(Number(input.value) || 0))])),
        was: {station: item.dataset.wasStation, units: Object.fromEntries([...item.querySelectorAll('[data-unit]')].filter(input => input.dataset.was !== '').map(input =>
          [input.dataset.unit, Number(input.dataset.was)]))},
      }));
    }

    function settled(realm) {
      drafts?.forget(node('le-regiments-rows'));
      drafts?.put(`raised:${realm.id}`, undefined);
    }

    async function keep() {
      const realm = chosen();
      if (!realm) return;
      state.loreOverrides = state.loreOverrides || {};
      state.loreOverrides.regiments = nextOverrides(state.loreOverrides.regiments, readRows(realm));
      node('le-regiments-keep').disabled = true;
      const name = realm.name;
      if (await save(`the armies of ${name}`)) { settled(realm); onChanged(); render(); status('Kept as the armies of {name}.', {name}); }
    }

    async function useWorlds() {
      const realm = chosen();
      if (!realm) return;
      const worldIds = [...regimentsOf(realm).map(row => row.id), ...(state.loreOverrides?.regiments?.removed || [])
        .filter(id => id.includes(`_${realm.id}_`))];
      state.loreOverrides = state.loreOverrides || {};
      state.loreOverrides.regiments = withoutRealm(state.loreOverrides.regiments, realm.id, worldIds);
      const name = realm.name;
      if (await save(`going back to the world's armies for ${name}`)) {
        settled(realm);
        onChanged();
        render();
        status("{name} has the world's armies again.", {name});
      }
    }

    return Object.freeze({mount, render});
  }

  return {create, nextOverrides, withoutRealm, UNITS};
}));
