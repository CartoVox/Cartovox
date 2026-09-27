/* The provinces of the realm chosen in the lore editor (world/provinces.py):
   each province's name and what it is, and how finely every realm is
   divided. Names and descriptions are lore edits (provinces.edits), so they
   survive rebuilds and undo; a new size divides every realm again when it is
   kept. */
(function attachAtlasProvinceEditor(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasProvinceEditor = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function provinceEditorModule() {
  'use strict';

  const SIZES = [['fewer', 'Fewer, larger provinces'], ['balanced', 'Balanced'], ['more', 'More, smaller provinces']];

  /* The author's provinces once these rows are kept as shown: a name that is
     the world's own is not an edit, and a row with nothing of the author's
     left in it gives its province back to the world. */
  function nextOverrides(current, rows, size) {
    const edits = {...(current?.edits || {})};
    for (const row of rows) {
      const edit = {};
      const name = String(row.name || '').trim();
      const description = String(row.description || '').trim();
      if (name && name !== row.generated) edit.name = name;
      if (description) edit.description = description;
      if (Object.keys(edit).length) edits[row.id] = edit; else delete edits[row.id];
    }
    return {size: size || current?.size || 'balanced', edits};
  }

  /* The author's provinces with these provinces' edits taken out. */
  function withoutProvinces(current, ids) {
    const drop = new Set(ids.map(String));
    return {size: current?.size || 'balanced',
      edits: Object.fromEntries(Object.entries(current?.edits || {}).filter(([id]) => !drop.has(id)))};
  }

  function create({document: doc, state, escapeHtml, save, changed: onChanged = () => {}}) {
    const node = id => doc.getElementById(id);
    let mounted = false;
    const lore = () => state.activeWorldData?.lore || null;
    const status = text => { const line = node('le-provinces-status'); if (line) line.textContent = text; };
    const km2 = value => `${Math.round(Number(value) || 0).toLocaleString()} km²`;

    function mount() {
      if (mounted) return true;
      const anchor = node('le-diplomacy') || node('le-arms') || node('le-realm-select')?.closest('.le-group');
      if (!anchor) return false;
      mounted = true;
      const group = doc.createElement('div');
      group.className = 'le-group le-provinces';
      group.id = 'le-provinces';
      group.innerHTML = `
        <label>Provinces of the chosen realm</label>
        <p class="side-note">Each realm's land divided among its towns, grown from every seat the way the realms were. Name them and say what they are; yours are kept through rebuilds.</p>
        <div id="le-provinces-rows" class="le-provinces-rows"></div>
        <label class="le-provinces-size">Every realm <select id="le-provinces-size" aria-label="How finely every realm is divided">${SIZES.map(([id, label]) =>
          `<option value="${id}">${label}</option>`).join('')}</select></label>
        <div class="btn-row">
          <button type="button" id="le-provinces-keep" class="btn btn-primary btn-sm" disabled>Keep these provinces</button>
          <button type="button" id="le-provinces-world" class="btn btn-ghost btn-sm">Use the world's names</button>
        </div>
        <p id="le-provinces-status" class="side-note" role="status"></p>`;
      anchor.after(group);
      const changed = () => { node('le-provinces-keep').disabled = false; status('Not kept yet.'); };
      group.addEventListener('input', changed);
      group.addEventListener('change', changed);
      node('le-realm-select').addEventListener('change', render);
      node('le-provinces-keep').addEventListener('click', keep);
      node('le-provinces-world').addEventListener('click', useWorlds);
      new MutationObserver(render).observe(node('le-realm-select'), {childList: true});
      return true;
    }

    const chosen = () => {
      const value = node('le-realm-select')?.value;
      return (lore()?.realms || []).find(row => row.id === value || row.name === value) || null;
    };
    const provincesOf = realm => (lore()?.provinces || []).filter(row => realm && row.realm_id === realm.id)
      .sort((a, b) => (b.capital ? 1 : 0) - (a.capital ? 1 : 0) || (b.share_pct || 0) - (a.share_pct || 0));

    // A world saved before provinces existed has none until it is divided.
    const undivided = () => Boolean(lore()) && !Array.isArray(lore().provinces);

    function render() {
      if (!mount()) return;
      const realm = chosen(), rows = node('le-provinces-rows'), keepButton = node('le-provinces-keep');
      keepButton.disabled = true;
      keepButton.textContent = 'Keep these provinces';
      node('le-provinces-size').value = state.loreOverrides?.provinces?.size || 'balanced';
      const provinces = provincesOf(realm);
      node('le-provinces-world').disabled = !provinces.some(row => row.authored);
      if (undivided()) {
        rows.innerHTML = '<p class="side-note le-provinces-none">This world has not been divided into provinces yet.</p>';
        keepButton.textContent = 'Divide every realm';
        keepButton.disabled = false;
        return;
      }
      if (!realm) { rows.innerHTML = ''; return; }
      if (!provinces.length) {
        rows.innerHTML = `<p class="side-note le-provinces-none">${escapeHtml(realm.name)} is not divided: it has too few towns, or too little ground, for provinces at this size.</p>`;
        return;
      }
      rows.innerHTML = provinces.map(row => {
        const count = (row.settlements || []).length;
        return `<div class="le-province" data-province="${escapeHtml(row.id)}">
          <input type="text" maxlength="120" data-province-name="${escapeHtml(row.id)}" data-generated="${escapeHtml(row.generated_name || row.name)}"
                 value="${escapeHtml(row.name)}" aria-label="Name of ${escapeHtml(row.name)}">
          <span class="le-province-meta">seat ${escapeHtml(row.seat || '')}${row.capital ? ' (the capital)' : ''} · ${count} settlement${count === 1 ? '' : 's'} · ${km2(row.area_km2)}${row.authored ? ' · <em>yours</em>' : ''}</span>
          <textarea rows="2" maxlength="2000" data-province-description="${escapeHtml(row.id)}" aria-label="What ${escapeHtml(row.name)} is"
                    placeholder="What this province is: its people, its lord, its trouble">${escapeHtml(row.description || '')}</textarea>
        </div>`;
      }).join('');
    }

    async function keep() {
      const realm = chosen();
      if (!realm) return;
      const rows = [...node('le-provinces-rows').querySelectorAll('.le-province')].map(item => ({
        id: item.dataset.province,
        name: item.querySelector('[data-province-name]').value,
        generated: item.querySelector('[data-province-name]').dataset.generated,
        description: item.querySelector('[data-province-description]').value,
      }));
      const size = node('le-provinces-size').value;
      const first = undivided();
      const resized = first || size !== (state.loreOverrides?.provinces?.size || 'balanced');
      state.loreOverrides = state.loreOverrides || {};
      state.loreOverrides.provinces = nextOverrides(state.loreOverrides.provinces, rows, size);
      node('le-provinces-keep').disabled = true;
      const name = realm.name;
      if (resized) status('Dividing every realm again…');
      if (await save(resized ? 'a new division into provinces' : `the provinces of ${name}`)) {
        onChanged();
        render();
        const count = `${provincesOf(chosen()).length} provinces in ${name}`;
        status(first ? `Every realm divided: ${count}.` : resized ? `Every realm divided again: ${count}.`
          : `Kept as the provinces of ${name}.`);
      }
    }

    async function useWorlds() {
      const realm = chosen();
      if (!realm) return;
      state.loreOverrides = state.loreOverrides || {};
      state.loreOverrides.provinces = withoutProvinces(state.loreOverrides.provinces, provincesOf(realm).map(row => row.id));
      const name = realm.name;
      if (await save(`going back to the world's provinces for ${name}`)) {
        onChanged();
        render();
        status(`${name}'s provinces have the world's names again.`);
      }
    }

    return Object.freeze({mount, render});
  }

  return {create, nextOverrides, withoutProvinces, SIZES};
}));
