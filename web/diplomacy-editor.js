/* Relations between realms, for the realm chosen in the lore editor
   (world/diplomacy.py): its stance toward every other realm, and its
   overlord. The world's own relations come from its borders and peoples; any
   stance set here is a lore edit (diplomacy.pairs / diplomacy.vassals), so it
   survives rebuilds and undo, and the Compendium, the dossiers and each realm's
   allies and rivals follow it. */
(function attachAtlasDiplomacyEditor(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasDiplomacyEditor = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function diplomacyEditorModule() {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const STANCES = [['alliance', 'Allied'], ['friendly', 'Friendly'], ['neutral', 'Neutral'],
    ['suspicious', 'Suspicious'], ['rivalry', 'Rivals'], ['war', 'At war'], ['no contact', 'No contact']];

  function pairKey(a, b) {
    return [String(a), String(b)].sort().join('|');
  }

  /* The author's diplomacy after this realm's rows are set as shown. */
  function nextOverrides(current, realmId, chosen, overlord) {
    const pairs = {...(current?.pairs || {})};
    const vassals = {...(current?.vassals || {})};
    for (const [other, stance] of Object.entries(chosen)) pairs[pairKey(realmId, other)] = stance;
    if (overlord) vassals[realmId] = overlord; else delete vassals[realmId];
    return {pairs, vassals};
  }

  /* The author's diplomacy with everything about this realm taken out. */
  function withoutRealm(current, realmId) {
    const pairs = Object.fromEntries(Object.entries(current?.pairs || {})
      .filter(([key]) => !key.split('|').includes(String(realmId))));
    const vassals = Object.fromEntries(Object.entries(current?.vassals || {})
      .filter(([vassal, lord]) => vassal !== String(realmId) && lord !== String(realmId)));
    return {pairs, vassals};
  }

  function create({document: doc, state, escapeHtml, save}) {
    const node = id => doc.getElementById(id);
    let mounted = false;
    const lore = () => state.activeWorldData?.lore || null;
    const status = (text, values) => { const line = node('le-diplomacy-status'); if (line) line.textContent = t(text, values); };

    function mount() {
      if (mounted) return true;
      const anchor = node('le-arms') || node('le-realm-select')?.closest('.le-group');
      if (!anchor) return false;
      mounted = true;
      const group = doc.createElement('div');
      group.className = 'le-group le-diplomacy';
      group.id = 'le-diplomacy';
      group.innerHTML = `
        <label data-i18n="Relations of the chosen realm">Relations of the chosen realm</label>
        <p class="side-note" data-i18n="The world&#x27;s own come from borders and peoples; yours are marked.">The world's own come from borders and peoples; yours are marked.</p>
        <label class="le-diplomacy-overlord" data-i18n="Overlord">Overlord <select id="le-diplomacy-overlord" aria-label="Overlord" data-i18n-attrs="aria-label"></select></label>
        <div id="le-diplomacy-rows" class="le-diplomacy-rows"></div>
        <div class="btn-row">
          <button type="button" id="le-diplomacy-keep" class="btn btn-primary btn-sm" disabled data-i18n="Keep these relations">Keep these relations</button>
          <button type="button" id="le-diplomacy-world" class="btn btn-ghost btn-sm" data-i18n="Use the world&#x27;s relations">Use the world's relations</button>
        </div>
        <p id="le-diplomacy-status" class="side-note" role="status"></p>`;
      anchor.after(group);
      group.addEventListener('change', () => { node('le-diplomacy-keep').disabled = false; status('Not kept yet.'); });
      node('le-realm-select').addEventListener('change', render);
      node('le-diplomacy-keep').addEventListener('click', keep);
      node('le-diplomacy-world').addEventListener('click', useWorlds);
      new MutationObserver(render).observe(node('le-realm-select'), {childList: true});
      return true;
    }

    const chosen = () => {
      const value = node('le-realm-select')?.value;
      return (lore()?.realms || []).find(row => row.id === value || row.name === value) || null;
    };

    function render() {
      if (!mount()) return;
      const realm = chosen(), rows = node('le-diplomacy-rows');
      node('le-diplomacy-keep').disabled = true;
      if (!realm) { rows.innerHTML = ''; node('le-diplomacy-overlord').innerHTML = ''; return; }
      const others = (lore()?.realms || []).filter(row => row.id && row.id !== realm.id);
      const byId = new Map((realm.relations || []).map(row => [row.id, row]));
      rows.innerHTML = others.map(other => {
        const relation = byId.get(other.id) || {stance: 'neutral'};
        return `<label class="le-diplomacy-row" data-realm="${escapeHtml(other.id)}">
          <span>${escapeHtml(other.name)} <em>${escapeHtml(relation.authored ? t('(yours)') : t('(suggested)'))}</em></span>
          <select data-stance="${escapeHtml(other.id)}" data-was="${escapeHtml(relation.stance)}" aria-label="${escapeHtml(t('Stance toward {name}', {name: other.name}))}">${STANCES.map(([id, label]) =>
            `<option value="${id}"${id === relation.stance ? ' selected' : ''}>${escapeHtml(t(label))}</option>`).join('')}</select></label>`;
      }).join('');
      const overlordId = (lore()?.realms || []).find(row => row.name === realm.overlord)?.id || '';
      node('le-diplomacy-overlord').innerHTML = '<option value="" data-i18n="No overlord">No overlord</option>'
        + others.map(other => `<option value="${escapeHtml(other.id)}"${other.id === overlordId ? ' selected' : ''}>${escapeHtml(other.name)}</option>`).join('');
    }

    async function keep() {
      const realm = chosen();
      if (!realm) return;
      const changed = {};
      for (const select of node('le-diplomacy-rows').querySelectorAll('select[data-stance]')) {
        if (select.value !== select.dataset.was) changed[select.dataset.stance] = select.value;
      }
      // Overlords are only ever the author's, so the picker is the whole answer.
      state.loreOverrides = state.loreOverrides || {};
      state.loreOverrides.diplomacy = nextOverrides(state.loreOverrides.diplomacy, realm.id, changed,
        node('le-diplomacy-overlord').value);
      node('le-diplomacy-keep').disabled = true;
      const name = realm.name;
      if (await save(`the relations of ${name}`)) { render(); status('Kept as the relations of {name}.', {name}); }
    }

    async function useWorlds() {
      const realm = chosen();
      if (!realm) return;
      state.loreOverrides = state.loreOverrides || {};
      state.loreOverrides.diplomacy = withoutRealm(state.loreOverrides.diplomacy, realm.id);
      const name = realm.name;
      if (await save(`going back to the world's relations for ${name}`)) { render(); status("{name} has the world's relations again.", {name}); }
    }

    return Object.freeze({mount, render});
  }

  return {create, pairKey, nextOverrides, withoutRealm};
}));
