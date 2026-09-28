/* The provinces of the realm chosen in the lore editor (world/provinces.py),
   and, in a world divided deeper, the counties, baronies and so on inside
   them (world/divisions.py): each one's name and what it is, how finely
   every realm is divided and how many levels deep. Names and descriptions
   are lore edits (provinces.edits), so they survive rebuilds and undo; a new
   size or depth divides every realm again when it is kept. */
(function attachAtlasProvinceEditor(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasProvinceEditor = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function provinceEditorModule() {
  'use strict';

  const SIZES = [['fewer', 'Fewer, larger provinces'], ['balanced', 'Balanced'], ['more', 'More, smaller provinces']];
  // How many levels below each realm: the provinces, then their parts, and
  // so on. The words each realm uses for them are its own.
  const DEPTHS = [[1, 'Provinces only'], [2, 'Two levels deep'], [3, 'Three levels deep'], [4, 'Four levels deep']];

  /* The author's provinces once these rows are kept as shown: a name that is
     the world's own is not an edit, and a row with nothing of the author's
     left in it gives its province back to the world. A depth is kept only
     when the world is divided deeper than its provinces, and a realm's own
     depth (``realmDepths``, by realm id; null for the world's) only when it
     differs from the world's. */
  function nextOverrides(current, rows, size, depth, realmDepths) {
    const edits = {...(current?.edits || {})};
    for (const row of rows) {
      const edit = {};
      const name = String(row.name || '').trim();
      const description = String(row.description || '').trim();
      if (name && name !== row.generated) edit.name = name;
      if (description) edit.description = description;
      if (Object.keys(edit).length) edits[row.id] = edit; else delete edits[row.id];
    }
    const levels = Number(depth ?? current?.depth ?? 1) || 1;
    const realms = ownDepths({...(current?.realm_depths || {}), ...(realmDepths || {})}, levels);
    return {size: size || current?.size || 'balanced', ...(levels > 1 ? {depth: levels} : {}),
      ...(Object.keys(realms).length ? {realm_depths: realms} : {}), edits};
  }

  /* The realms whose depth is their own: none at the world's depth. */
  function ownDepths(depths, world) {
    return Object.fromEntries(Object.entries(depths || {})
      .map(([id, value]) => [id, Number(value) || 0])
      .filter(([id, value]) => id && value >= 1 && value <= 4 && value !== world)
      .sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0)));
  }

  /* The author's provinces with these provinces' edits taken out. */
  function withoutProvinces(current, ids) {
    const drop = new Set(ids.map(String));
    const levels = Number(current?.depth || 1);
    const realms = ownDepths(current?.realm_depths, levels);
    return {size: current?.size || 'balanced', ...(levels > 1 ? {depth: levels} : {}),
      ...(Object.keys(realms).length ? {realm_depths: realms} : {}),
      edits: Object.fromEntries(Object.entries(current?.edits || {}).filter(([id]) => !drop.has(id)))};
  }

  /* The word a division is called by: "County of {}" is a County. */
  function termWord(term) {
    return String(term || '').replace('{}', ' ').split(/\s+/).filter(part => part && part.toLowerCase() !== 'of')
      .join(' ') || 'Division';
  }

  function create({document: doc, state, escapeHtml, save, changed: onChanged = () => {},
    fetch: request = null, openChildMap = null}) {
    const node = id => doc.getElementById(id);
    let mounted = false;
    // The division whose parts are shown, from the realm down: [{id, name}].
    let path = [];
    let parts = null;
    let turn = 0;
    const lore = () => state.activeWorldData?.lore || null;
    const status = text => { const line = node('le-provinces-status'); if (line) line.textContent = text; };
    const km2 = value => `${Math.round(Number(value) || 0).toLocaleString()} km²`;
    const depthNow = () => Number(state.loreOverrides?.provinces?.depth || 1) || 1;
    // A realm's own depth, or the world's when it has none.
    const realmDepth = realm => Number(state.loreOverrides?.provinces?.realm_depths?.[realm?.id]) || depthNow();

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
        <nav id="le-provinces-path" class="le-provinces-path hidden" aria-label="Which division's parts are shown"></nav>
        <div id="le-provinces-rows" class="le-provinces-rows"></div>
        <label class="le-provinces-size">Every realm <select id="le-provinces-size" aria-label="How finely every realm is divided">${SIZES.map(([id, label]) =>
          `<option value="${id}">${label}</option>`).join('')}</select></label>
        <label class="le-provinces-size">Levels <select id="le-provinces-depth" aria-label="How many levels below each realm">${DEPTHS.map(([id, label]) =>
          `<option value="${id}">${label}</option>`).join('')}</select></label>
        <label class="le-provinces-size">This realm <select id="le-provinces-realm-depth" aria-label="How many levels below the chosen realm"><option value="">As every realm</option>${DEPTHS.map(([id, label]) =>
          `<option value="${id}">${label}</option>`).join('')}</select></label>
        <p class="side-note">Deeper levels divide each province again, in the realm's own words: a duchy into counties, a county into baronies, a barony into domains.</p>
        <div class="btn-row">
          <button type="button" id="le-provinces-keep" class="btn btn-primary btn-sm" disabled>Keep these provinces</button>
          <button type="button" id="le-provinces-world" class="btn btn-ghost btn-sm">Use the world's names</button>
        </div>
        <p id="le-provinces-status" class="side-note" role="status"></p>`;
      anchor.after(group);
      const changed = event => {
        if (event?.target?.closest?.('[data-province-open], [data-province-map], [data-province-up]')) return;
        node('le-provinces-keep').disabled = false; status('Not kept yet.');
      };
      group.addEventListener('input', changed);
      group.addEventListener('change', changed);
      group.addEventListener('click', onClick);
      node('le-realm-select').addEventListener('change', () => { path = []; parts = null; render(); });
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

    /* The parts of the division at the end of the path, read from the world
       (they are written beside it, not into its lore); the realm's own
       provinces come from the lore, with how many parts each has. */
    async function loadParts() {
      const realm = chosen();
      const parent = path.length ? path[path.length - 1].id : realm?.id;
      if (!parent || !request || !state.activeWorldId || (!path.length && realmDepth(realm) < 2)) {
        parts = null;
        return;
      }
      const mine = ++turn;
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(state.activeWorldId)}/divisions?parent=${encodeURIComponent(parent)}`);
        const body = await response.json();
        if (mine !== turn) return;
        parts = response.ok ? {parent, rows: body.rows || []} : {parent, rows: [], error: body.error || ''};
      } catch (_) {
        if (mine === turn) parts = {parent, rows: [], error: 'The divisions could not be read.'};
      }
      if (mine === turn) paint();
    }

    function rowHtml(row) {
      const count = (row.settlements || []).length;
      const seat = row.manor ? `manor ${escapeHtml(row.seat || '')}` : `seat ${escapeHtml(row.seat || '')}`;
      const inner = Number(row.children || 0);
      return `<div class="le-province" data-province="${escapeHtml(row.id)}">
          <input type="text" maxlength="120" data-province-name="${escapeHtml(row.id)}" data-generated="${escapeHtml(row.generated_name || row.name)}"
                 value="${escapeHtml(row.name)}" aria-label="Name of ${escapeHtml(row.name)}">
          <span class="le-province-meta">${seat}${row.capital ? ' (the capital)' : ''} · ${count} settlement${count === 1 ? '' : 's'} · ${km2(row.area_km2)}${row.authored ? ' · <em>yours</em>' : ''}</span>
          <textarea rows="2" maxlength="2000" data-province-description="${escapeHtml(row.id)}" aria-label="What ${escapeHtml(row.name)} is"
                    placeholder="What this ${escapeHtml(termWord(row.term).toLowerCase())} is: its people, its lord, its trouble">${escapeHtml(row.description || '')}</textarea>
          <span class="le-province-actions">
            ${inner ? `<button type="button" class="btn btn-ghost btn-sm" data-province-open="${escapeHtml(row.id)}" data-province-label="${escapeHtml(row.name)}">${inner} ${escapeHtml(row.child_word || 'parts')} ›</button>` : ''}
            ${typeof openChildMap === 'function' ? `<button type="button" class="btn btn-ghost btn-sm" data-province-map="${escapeHtml(row.id)}" data-province-label="${escapeHtml(row.name)}" title="A regional child map framed on ${escapeHtml(row.name)}, its borders drawn in">Child map</button>` : ''}
          </span>
        </div>`;
    }

    function paint() {
      const realm = chosen(), rows = node('le-provinces-rows');
      const nav = node('le-provinces-path');
      nav.classList.toggle('hidden', !path.length);
      nav.innerHTML = path.length ? [`<button type="button" class="btn btn-ghost btn-sm" data-province-up="0">${escapeHtml(realm?.name || 'Realm')}</button>`,
        ...path.map((step, index) => index === path.length - 1 ? `<strong>${escapeHtml(step.name)}</strong>`
          : `<button type="button" class="btn btn-ghost btn-sm" data-province-up="${index + 1}">${escapeHtml(step.name)}</button>`)].join(' › ') : '';
      if (path.length) {
        const list = parts && parts.parent === path[path.length - 1].id ? parts.rows : null;
        if (!list) { rows.innerHTML = '<p class="side-note">Reading its parts…</p>'; return; }
        if (!list.length) {
          rows.innerHTML = `<p class="side-note le-provinces-none">${escapeHtml(parts.error || `${path[path.length - 1].name} is not divided further: it is too small for parts at this size.`)}</p>`;
          return;
        }
        rows.innerHTML = list.map(rowHtml).join('');
        return;
      }
      const provinces = provincesOf(realm);
      const inner = new Map((parts && parts.parent === realm?.id ? parts.rows : []).map(row => [row.id, row]));
      rows.innerHTML = provinces.map(row => rowHtml({...row, children: inner.get(row.id)?.children || 0,
        child_word: inner.get(row.id)?.child_word || ''})).join('');
    }

    function render() {
      if (!mount()) return;
      const realm = chosen(), rows = node('le-provinces-rows'), keepButton = node('le-provinces-keep');
      keepButton.disabled = true;
      keepButton.textContent = 'Keep these provinces';
      node('le-provinces-size').value = state.loreOverrides?.provinces?.size || 'balanced';
      node('le-provinces-depth').value = String(depthNow());
      const own = state.loreOverrides?.provinces?.realm_depths?.[realm?.id];
      node('le-provinces-realm-depth').value = own ? String(own) : '';
      node('le-provinces-realm-depth').disabled = !realm;
      if (path.length && realmDepth(realm) <= path.length) path = path.slice(0, Math.max(0, realmDepth(realm) - 1));
      const provinces = provincesOf(realm);
      node('le-provinces-world').disabled = !provinces.some(row => row.authored) && !path.length;
      node('le-provinces-path').classList.add('hidden');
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
      paint();
      loadParts();
    }

    function onClick(event) {
      const open = event.target.closest('[data-province-open]');
      if (open) {
        path.push({id: open.dataset.provinceOpen, name: open.dataset.provinceLabel || open.dataset.provinceOpen});
        parts = null;
        paint();
        loadParts();
        return;
      }
      const up = event.target.closest('[data-province-up]');
      if (up) {
        path = path.slice(0, Number(up.dataset.provinceUp) || 0);
        parts = null;
        paint();
        loadParts();
        return;
      }
      const map = event.target.closest('[data-province-map]');
      if (map && typeof openChildMap === 'function') {
        openChildMap(`division:${map.dataset.provinceMap}`, map.dataset.provinceLabel || '', map);
      }
    }

    async function keep() {
      const realm = chosen();
      if (!realm && !undivided()) return;
      const rows = [...node('le-provinces-rows').querySelectorAll('.le-province')].map(item => ({
        id: item.dataset.province,
        name: item.querySelector('[data-province-name]').value,
        generated: item.querySelector('[data-province-name]').dataset.generated,
        description: item.querySelector('[data-province-description]').value,
      }));
      const size = node('le-provinces-size').value;
      const depth = Number(node('le-provinces-depth').value) || 1;
      const ownChoice = Number(node('le-provinces-realm-depth').value) || null;
      const before = realmDepth(realm);
      const first = undivided();
      const deeper = depth !== depthNow() || (realm && (ownChoice || depth) !== before);
      const resized = first || deeper || size !== (state.loreOverrides?.provinces?.size || 'balanced');
      state.loreOverrides = state.loreOverrides || {};
      state.loreOverrides.provinces = nextOverrides(state.loreOverrides.provinces, rows, size, depth,
        realm ? {[realm.id]: ownChoice} : null);
      node('le-provinces-keep').disabled = true;
      const name = path.length ? path[path.length - 1].name : realm?.name || '';
      const levels = realmDepth(realm);
      if (resized) status(deeper && levels > 1 ? `Dividing ${realm?.name || 'every realm'} ${levels} levels deep…` : 'Dividing every realm again…');
      if (await save(resized ? 'a new division into provinces' : `the provinces of ${name}`)) {
        onChanged();
        render();
        const count = `${provincesOf(chosen()).length} provinces in ${realm?.name || ''}`;
        status(first ? `Every realm divided: ${count}.` : resized ? `Every realm divided again: ${count}`
          + (levels > 1 ? `, ${levels} levels deep.` : '.')
          : `Kept as the ${path.length ? 'parts' : 'provinces'} of ${name}.`);
      }
    }

    async function useWorlds() {
      const realm = chosen();
      if (!realm) return;
      const shown = [...node('le-provinces-rows').querySelectorAll('.le-province')].map(item => item.dataset.province);
      state.loreOverrides = state.loreOverrides || {};
      state.loreOverrides.provinces = withoutProvinces(state.loreOverrides.provinces,
        path.length ? shown : provincesOf(realm).map(row => row.id));
      const name = path.length ? path[path.length - 1].name : realm.name;
      if (await save(`going back to the world's names for ${name}`)) {
        onChanged();
        render();
        status(path.length ? `The parts of ${name} have the world's names again.`
          : `${name}'s provinces have the world's names again.`);
      }
    }

    return Object.freeze({mount, render});
  }

  return {create, nextOverrides, withoutProvinces, ownDepths, termWord, SIZES, DEPTHS};
}));
