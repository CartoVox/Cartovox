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
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps the device's own, as toLocaleString() wrote it.
  const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);

  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const SIZES = [['fewer', 'Fewer, larger provinces'], ['balanced', 'Balanced'], ['more', 'More, smaller provinces']];
  // How many levels below each realm: the provinces, then their parts, and
  // so on. The words each realm uses for them are its own.
  const DEPTHS = [[1, 'Provinces only'], [2, 'Two levels deep'], [3, 'Three levels deep'], [4, 'Four levels deep']];
  const PRESETS = {modern: ['Country', 'State', 'County'], feudal: ['Kingdom', 'Duchy', 'County']};
  function hierarchyNames(current) {
    return {...(current?.level_names ? {level_names: {...current.level_names}} : {}),
      ...(current?.realm_level_names ? {realm_level_names: {...current.realm_level_names}} : {})};
  }

  /* The author's provinces once these rows are kept as shown: a name that is
     the world's own is not an edit, and a row with nothing of the author's
     left in it gives its province back to the world. Keep an explicit depth
     so choosing provinces alone overrides automatic counties. A realm's own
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
    return {size: size || current?.size || 'balanced', depth: levels,
      ...(Object.keys(realms).length ? {realm_depths: realms} : {}), ...hierarchyNames(current), edits};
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
    return {size: current?.size || 'balanced', depth: levels,
      ...(Object.keys(realms).length ? {realm_depths: realms} : {}),
      ...hierarchyNames(current),
      edits: Object.fromEntries(Object.entries(current?.edits || {}).filter(([id]) => !drop.has(id)))};
  }

  /* The word a division is called by: "County of {}" is a County. */
  function termWord(term) {
    return String(term || '').replace('{}', ' ').split(/\s+/).filter(part => part && part.toLowerCase() !== 'of')
      .join(' ') || 'Division';
  }

  function create({document: doc, state, escapeHtml, save, changed: onChanged = () => {},
    fetch: request = null, openChildMap = null, showBorders = null}) {
    const node = id => doc.getElementById(id);
    const drafts = globalThis.AtlasHelpers?.rowDrafts?.(state);
    let mounted = false;
    // The division whose parts are shown, from the realm down: [{id, name}].
    let path = [];
    let parts = null;
    let turn = 0;
    const lore = () => state.activeWorldData?.lore || null;
    const status = text => { const line = node('le-provinces-status'); if (line) line.textContent = text; };
    const km2 = value => `${deviceNumber(Math.round(Number(value) || 0))} km²`;
    const depthNow = () => Number(state.loreOverrides?.provinces?.depth || 1) || 1;
    // A realm's own depth, or the world's when it has none.
    const realmDepth = realm => Number(state.loreOverrides?.provinces?.realm_depths?.[realm?.id]) || depthNow();

    const unkept = () => { node('le-provinces-keep').disabled = false; status(t('Not kept yet.')); };

    function mount() {
      if (mounted) return true;
      const anchor = node('le-diplomacy') || node('le-arms') || node('le-realm-select')?.closest('.le-group');
      if (!anchor) return false;
      mounted = true;
      const group = doc.createElement('div');
      group.className = 'le-group le-provinces';
      group.id = 'le-provinces';
      group.innerHTML = `
        <label data-i18n="Political hierarchy">Political hierarchy</label>
        <p class="side-note" data-i18n="Build countries, states and counties, or use your world&#x27;s own titles. Each border stays inside its parent territory.">Build countries, states and counties, or use your world's own titles. Each border stays inside its parent territory.</p>
        <div class="le-hierarchy-settings">
          <label data-i18n="Country / realm">Country / realm <select data-tip="Choose the realm whose subdivisions you want to edit." id="le-provinces-realm" aria-label="Country or realm to divide" data-i18n-attrs="aria-label"></select></label>
          <label data-i18n="Apply titles to">Apply titles to <select data-tip="Choose whether these titles apply to one realm or become the world default." id="le-hierarchy-scope"><option value="realm" data-i18n="This realm">This realm</option><option value="world" data-i18n="World default">World default</option></select></label>
          <label data-i18n="Hierarchy">Hierarchy <select data-tip="Choose the titles used at each level of government." id="le-hierarchy-preset"><option value="culture" data-i18n="Culture&#x27;s own titles">Culture's own titles</option><option value="modern" data-i18n="Country → State → County">Country → State → County</option><option value="feudal" data-i18n="Kingdom → Duchy → County">Kingdom → Duchy → County</option><option value="custom" data-i18n="Custom titles">Custom titles</option></select></label>
        </div>
        <div id="le-hierarchy-names" class="le-hierarchy-names">${Array.from({length: 5}, (_, level) =>
          `<label data-hierarchy-level="${level}">${escapeHtml(level ? t('Level {level}', { level }) : t('Top level'))}<input id="le-hierarchy-name-${level}" maxlength="40" placeholder="Culture's title" data-draft="${level}" aria-label="${escapeHtml(level ? t('Title for political level {level}', { level }) : t('Title for the country or realm'))}" data-i18n-attrs="placeholder"></label>`).join('')}</div>
        <p id="le-hierarchy-preview" class="le-hierarchy-preview" aria-live="polite"></p>
        <nav id="le-provinces-path" class="le-provinces-path hidden" aria-label="Which division's parts are shown" data-i18n-attrs="aria-label"></nav>
        <div id="le-provinces-rows" class="le-provinces-rows"></div>
        <label class="le-provinces-size" data-i18n="Every realm">Every realm <select data-tip="Choose the size of the provinces when dividing a realm." id="le-provinces-size" aria-label="How finely every realm is divided" data-i18n-attrs="aria-label">${SIZES.map(([id, label]) =>
          `<option value="${id}" data-i18n="${label}">${label}</option>`).join('')}</select></label>
        <label class="le-provinces-size" data-i18n="Levels">Levels <select data-tip="Choose how many administrative levels to create beneath each realm." id="le-provinces-depth" aria-label="How many levels below each realm" data-i18n-attrs="aria-label">${DEPTHS.map(([id, label]) =>
          `<option value="${id}" data-i18n="${label}">${label}</option>`).join('')}</select></label>
        <label class="le-provinces-size" data-i18n="This realm">This realm <select id="le-provinces-realm-depth" aria-label="How many levels below the chosen realm" data-i18n-attrs="aria-label"><option value="" data-i18n="As every realm">As every realm</option>${DEPTHS.map(([id, label]) =>
          `<option value="${id}" data-i18n="${label}">${label}</option>`).join('')}</select></label>
        <p class="side-note" data-i18n="Levels count below the country / realm. Two levels give states and their counties. Smaller divisions may use a manor as their seat.">Levels count below the country / realm. Two levels give states and their counties. Smaller divisions may use a manor as their seat.</p>
        <div class="btn-row">
          <button type="button" id="le-provinces-keep" class="btn btn-primary btn-sm" disabled data-i18n="Keep these provinces">Keep these provinces</button>
          <button type="button" id="le-provinces-world" class="btn btn-ghost btn-sm" data-i18n="Use the world&#x27;s names">Use the world's names</button>
          ${showBorders ? '<button type="button" data-tip="Inspect the administrative borders on the world map." id="le-hierarchy-map" class="btn btn-ghost btn-sm" data-i18n="Show borders on map">Show borders on map</button>' : ''}
        </div>
        <p id="le-provinces-status" class="side-note" role="status"></p>`;
      anchor.after(group);
      const changed = event => {
        if (event?.target?.closest?.('[data-province-open], [data-province-map], [data-province-up]')) return;
        if (event?.target?.id === 'le-provinces-realm' || event?.target?.id === 'le-hierarchy-scope') return;
        if (event?.target?.id?.startsWith('le-hierarchy-name-')) node('le-hierarchy-preset').value = 'custom';
        drafts?.note(event?.target);
        preview();
        unkept();
      };
      group.addEventListener('input', changed);
      group.addEventListener('change', changed);
      group.addEventListener('click', onClick);
      node('le-realm-select').addEventListener('change', () => { path = []; parts = null; render(); });
      node('le-provinces-keep').addEventListener('click', keep);
      node('le-provinces-world').addEventListener('click', useWorlds);
      node('le-provinces-realm').addEventListener('change', () => {
        node('le-realm-select').value = node('le-provinces-realm').value;
        node('le-realm-select').dispatchEvent(new Event('change', {bubbles: true}));
      });
      node('le-hierarchy-scope').addEventListener('change', renderTitles);
      node('le-hierarchy-preset').addEventListener('change', () => {
        const preset = PRESETS[node('le-hierarchy-preset').value];
        for (let level = 0; level <= 4; level++) {
          node(`le-hierarchy-name-${level}`).value = preset?.[level] || '';
          drafts?.note(node(`le-hierarchy-name-${level}`));
        }
        if (preset) node(node('le-hierarchy-scope').value === 'world' ? 'le-provinces-depth' : 'le-provinces-realm-depth').value = '2';
        preview();
      });
      node('le-hierarchy-map')?.addEventListener('click', showBorders);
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

    function titleWords() {
      return Object.fromEntries(Array.from({length: 5}, (_, level) => [String(level),
        node(`le-hierarchy-name-${level}`).value.replace(/[{}]/g, '').trim()]).filter(([, word]) => word));
    }

    function renderTitles() {
      const current = state.loreOverrides?.provinces || {};
      const words = node('le-hierarchy-scope').value === 'world' ? current.level_names
        : current.realm_level_names?.[chosen()?.id];
      node('le-hierarchy-names').dataset.draftRow = `titles:${node('le-hierarchy-scope').value === 'world' ? 'world' : chosen()?.id}`;
      for (let level = 0; level <= 4; level++) {
        const field = node(`le-hierarchy-name-${level}`);
        field.value = field.defaultValue = words?.[level] || '';
      }
      node('le-hierarchy-preset').value = Object.keys(PRESETS).find(key =>
        PRESETS[key].every((word, level) => words?.[level] === word) && Object.keys(words || {}).length === 3)
        || (Object.keys(words || {}).length ? 'custom' : 'culture');
      if (drafts?.restore(node('le-hierarchy-names'))) { node('le-hierarchy-preset').value = 'custom'; unkept(); }
      preview();
    }

    function preview() {
      const world = Number(node('le-provinces-depth').value) || 1;
      const levels = node('le-hierarchy-scope').value === 'world' ? world
        : Number(node('le-provinces-realm-depth').value) || world;
      const words = titleWords(), defaults = state.loreOverrides?.provinces?.level_names || {};
      const labels = ['Realm', 'Province', 'County', 'Barony', 'Domain'];
      node('le-hierarchy-preview').textContent = Array.from({length: levels + 1}, (_, level) =>
        words[level] || (node('le-hierarchy-scope').value === 'realm' && defaults[level]) || t(labels[level])).join(' → ');
      for (const item of node('le-hierarchy-names').querySelectorAll('[data-hierarchy-level]')) {
        item.hidden = Number(item.dataset.hierarchyLevel) > levels;
      }
    }

    /* The parts of the division at the end of the path, read from the world
       (they are written beside it, not into its lore); the realm's own
       provinces come from the lore, with how many parts each has. */
    async function loadParts() {
      const mine = ++turn;
      const realm = chosen();
      const parent = path.length ? path[path.length - 1].id : realm?.id;
      if (!parent || !request || !state.activeWorldId || (!path.length && realmDepth(realm) < 2)) {
        parts = null;
        return;
      }
      try {
        const response = await request(`/api/worlds/${encodeURIComponent(state.activeWorldId)}/divisions?parent=${encodeURIComponent(parent)}`);
        const body = await response.json();
        if (mine !== turn) return;
        parts = response.ok ? {parent, rows: body.rows || []} : {parent, rows: [], error: body.error || ''};
      } catch (_) {
        if (mine === turn) parts = {parent, rows: [], error: t('The divisions could not be read.')};
      }
      if (mine === turn) paint();
    }

    function rowHtml(row) {
      const count = (row.settlements || []).length;
      const seat = escapeHtml(row.manor ? t('manor {name}', { name: row.seat || '' }) : t('seat {name}', { name: row.seat || '' }));
      const inner = Number(row.children || 0);
      return `<div class="le-province" data-province="${escapeHtml(row.id)}" data-draft-row="province:${escapeHtml(row.id)}">
          <input type="text" maxlength="120" data-draft="name" data-province-name="${escapeHtml(row.id)}" data-generated="${escapeHtml(row.generated_name || row.name)}"
                 value="${escapeHtml(row.name)}" aria-label="${escapeHtml(t('Name of {name}', { name: row.name }))}">
          <span class="le-province-meta">${seat}${row.capital ? ` ${escapeHtml(t('(the capital)'))}` : ''} · ${escapeHtml(count === 1 ? t('1 settlement') : t('{count} settlements', { count }))} · ${km2(row.area_km2)}${row.authored ? ` · <em>${escapeHtml(t('yours'))}</em>` : ''}</span>
          <textarea rows="2" maxlength="2000" data-draft="description" data-province-description="${escapeHtml(row.id)}" aria-label="${escapeHtml(t('What {name} is', { name: row.name }))}"
                    placeholder="${escapeHtml(t('What this {kind} is: its people, its lord, its trouble', { kind: termWord(row.term).toLowerCase() }))}">${escapeHtml(row.description || '')}</textarea>
          <span class="le-province-actions">
            ${inner ? `<button type="button" class="btn btn-ghost btn-sm" data-province-open="${escapeHtml(row.id)}" data-province-label="${escapeHtml(row.name)}">${inner} ${escapeHtml(row.child_word || t('parts'))} ›</button>` : ''}
            ${typeof openChildMap === 'function' ? `<button type="button" class="btn btn-ghost btn-sm" data-province-map="${escapeHtml(row.id)}" data-province-label="${escapeHtml(row.name)}" title="${escapeHtml(t('A working map framed on {name}, its borders drawn in', { name: row.name }))}" data-i18n="Working map">Working map</button>` : ''}
          </span>
        </div>`;
    }

    function paint() {
      const realm = chosen(), rows = node('le-provinces-rows');
      const nav = node('le-provinces-path');
      nav.classList.toggle('hidden', !path.length);
      nav.innerHTML = path.length ? [`<button type="button" class="btn btn-ghost btn-sm" data-province-up="0">${escapeHtml(realm?.name || t('Realm'))}</button>`,
        ...path.map((step, index) => index === path.length - 1 ? `<strong>${escapeHtml(step.name)}</strong>`
          : `<button type="button" class="btn btn-ghost btn-sm" data-province-up="${index + 1}">${escapeHtml(step.name)}</button>`)].join(' › ') : '';
      if (path.length) {
        const list = parts && parts.parent === path[path.length - 1].id ? parts.rows : null;
        if (!list) { rows.innerHTML = '<p class="side-note" data-i18n="Reading its parts…">Reading its parts…</p>'; return; }
        if (!list.length) {
          rows.innerHTML = `<p class="side-note le-provinces-none">${escapeHtml(parts.error || t('{name} is not divided further: it is too small for parts at this size.', { name: path[path.length - 1].name }))}</p>`;
          return;
        }
        rows.innerHTML = list.map(rowHtml).join('');
        if (drafts?.restore(rows)) unkept();
        return;
      }
      const provinces = provincesOf(realm);
      const inner = new Map((parts && parts.parent === realm?.id ? parts.rows : []).map(row => [row.id, row]));
      rows.innerHTML = provinces.map(row => rowHtml({...row, children: inner.get(row.id)?.children || 0,
        child_word: inner.get(row.id)?.child_word || ''})).join('');
      if (drafts?.restore(rows)) unkept();
    }

    function render() {
      if (!mount()) return;
      const realm = chosen(), rows = node('le-provinces-rows'), keepButton = node('le-provinces-keep');
      keepButton.disabled = true;
      keepButton.textContent = t('Keep these provinces');
      node('le-provinces-size').value = state.loreOverrides?.provinces?.size || 'balanced';
      node('le-provinces-depth').value = String(depthNow());
      const own = state.loreOverrides?.provinces?.realm_depths?.[realm?.id];
      node('le-provinces-realm-depth').value = own ? String(own) : '';
      node('le-provinces-realm-depth').disabled = !realm;
      node('le-provinces-realm').innerHTML = (lore()?.realms || []).map(row =>
        `<option value="${escapeHtml(row.id)}">${escapeHtml(row.name)}</option>`).join('');
      node('le-provinces-realm').value = realm?.id || '';
      renderTitles();
      if (path.length && realmDepth(realm) <= path.length) path = path.slice(0, Math.max(0, realmDepth(realm) - 1));
      const provinces = provincesOf(realm);
      node('le-provinces-world').disabled = !provinces.some(row => row.authored) && !path.length;
      node('le-provinces-path').classList.add('hidden');
      if (undivided()) {
        rows.innerHTML = '<p class="side-note le-provinces-none" data-i18n="This world has not been divided into provinces yet.">This world has not been divided into provinces yet.</p>';
        keepButton.textContent = t('Divide every realm');
        keepButton.disabled = false;
        return;
      }
      if (!realm) { rows.innerHTML = ''; return; }
      if (!provinces.length) {
        rows.innerHTML = `<p class="side-note le-provinces-none">${escapeHtml(t('{name} is not divided: it has too few towns, or too little ground, for provinces at this size.', { name: realm.name }))}</p>`;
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
      const settings = state.loreOverrides.provinces, words = titleWords();
      if (node('le-hierarchy-scope').value === 'world') {
        if (Object.keys(words).length) settings.level_names = words; else delete settings.level_names;
      } else if (realm) {
        const own = {...(settings.realm_level_names || {})};
        if (Object.keys(words).length) own[realm.id] = words; else delete own[realm.id];
        if (Object.keys(own).length) settings.realm_level_names = own; else delete settings.realm_level_names;
      }
      node('le-provinces-keep').disabled = true;
      const name = path.length ? path[path.length - 1].name : realm?.name || '';
      const levels = realmDepth(realm);
      if (resized) status(deeper && levels > 1 ? t('Dividing {name} {levels} levels deep…', { name: realm?.name || t('every realm'), levels }) : t('Dividing every realm again…'));
      if (await save(resized ? 'a new division into provinces' : `the provinces of ${name}`)) {
        drafts?.forget(node('le-provinces-rows'));
        drafts?.forget(node('le-hierarchy-names'));
        onChanged();
        render();
        const count = t('{count} provinces in {name}', { count: provincesOf(chosen()).length, name: realm?.name || '' });
        status(first ? t('Every realm divided: {count}.', { count }) : resized
          ? (levels > 1 ? t('Every realm divided again: {count}, {levels} levels deep.', { count, levels })
            : t('Every realm divided again: {count}.', { count }))
          : path.length ? t('Kept as the parts of {name}.', { name }) : t('Kept as the provinces of {name}.', { name }));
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
        drafts?.forget(node('le-provinces-rows'));
        onChanged();
        render();
        status(path.length ? t('The parts of {name} have the world\'s names again.', { name })
          : t('{name}\'s provinces have the world\'s names again.', { name }));
      }
    }

    return Object.freeze({mount, render});
  }

  return {create, nextOverrides, withoutProvinces, ownDepths, termWord, SIZES, DEPTHS};
}));
