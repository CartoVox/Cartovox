/* The markets of the realm chosen in the lore editor (world/markets.py):
   what each sells, what it is famous for, and notes. The world's goods come
   from the ground around each market; an author adds or strikes goods, and
   every market's prices are reckoned again from them when the edit is kept
   (a lore edit, markets.edits, so it survives rebuilds and undo). */
(function attachAtlasMarketEditor(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMarketEditor = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function marketEditorModule() {
  'use strict';

  /* world/markets.py GOODS, in the same order (a unit test compares them). */
  const GOODS = [
    ['grain', 'grain'],
    ['rice', 'rice'],
    ['fish', 'salt fish'],
    ['fruit', 'orchard fruit'],
    ['dates', 'dates'],
    ['livestock', 'livestock'],
    ['wool', 'wool'],
    ['hides', 'hides and leather'],
    ['dairy', 'cheese and preserved dairy'],
    ['horses', 'horses'],
    ['timber', 'timber'],
    ['hardwoods', 'hardwoods'],
    ['charcoal', 'charcoal'],
    ['resin', 'resin and pitch pine'],
    ['reeds', 'reeds and thatch'],
    ['peat', 'cut peat for fuel'],
    ['stone', 'building stone'],
    ['flax', 'flax and linen'],
    ['iron', 'iron and worked tools'],
    ['copper', 'copper and bronze'],
    ['bullion', 'silver and gold'],
    ['salt', 'salt'],
    ['coal', 'coal and coke'],
    ['pitch', 'pitch and lamp oil'],
    ['sulphur', 'sulphur'],
    ['rare_minerals', 'rare minerals and glass flux'],
    ['wine', 'wine'],
    ['oil', 'olive oil'],
    ['spices', 'spices'],
    ['dyes', 'dyestuffs'],
    ['furs', 'furs'],
    ['herbs', 'herbs and simples'],
    ['incense', 'incense and gums'],
    ['shells', 'shell goods and pearls']

  ];
  const LABEL = new Map(GOODS);

  /* The author's markets once these rows are kept as shown. */
  function nextOverrides(current, rows) {
    const edits = {...(current?.edits || {})};
    for (const row of rows) {
      const world = new Set(row.world), shown = new Set(row.goods);
      const edit = {};
      const added = [...shown].filter(good => !world.has(good)).sort();
      const removed = [...world].filter(good => !shown.has(good)).sort();
      if (added.length) edit.added = added;
      if (removed.length) edit.removed = removed;
      const famous = String(row.famous || '').trim();
      if (famous && famous !== row.generatedFamous) edit.famous_for = famous;
      if (String(row.notes || '').trim()) edit.notes = String(row.notes).trim();
      if (Object.keys(edit).length) edits[row.id] = edit; else delete edits[row.id];
    }
    return {edits};
  }

  function withoutMarkets(current, ids) {
    const drop = new Set(ids.map(String));
    return {edits: Object.fromEntries(Object.entries(current?.edits || {}).filter(([id]) => !drop.has(id)))};
  }

  function create({document: doc, state, escapeHtml, save, changed: onChanged = () => {}}) {
    const node = id => doc.getElementById(id);
    let mounted = false;
    const lore = () => state.activeWorldData?.lore || null;
    const status = text => { const line = node('le-markets-status'); if (line) line.textContent = text; };

    function mount() {
      if (mounted) return true;
      const anchor = node('le-regiments') || node('le-provinces') || node('le-realm-select')?.closest('.le-group');
      if (!anchor) return false;
      mounted = true;
      const group = doc.createElement('div');
      group.className = 'le-group le-markets';
      group.id = 'le-markets';
      group.innerHTML = `
        <label>Markets of the chosen realm</label>
        <p class="side-note">What each market's towns make; prices elsewhere follow how far a good must travel. Add or strike goods, and say what a market is famous for.</p>
        <div id="le-markets-rows" class="le-markets-rows"></div>
        <div class="btn-row">
          <button type="button" id="le-markets-keep" class="btn btn-primary btn-sm" disabled>Keep these markets</button>
          <button type="button" id="le-markets-world" class="btn btn-ghost btn-sm">Use the world's markets</button>
        </div>
        <p id="le-markets-status" class="side-note" role="status"></p>`;
      anchor.after(group);
      const changed = () => { node('le-markets-keep').disabled = false; status('Not kept yet.'); };
      group.addEventListener('input', event => { if (!event.target.matches('[data-market-add]')) changed(); });
      group.addEventListener('change', event => {
        const add = event.target.closest('[data-market-add]');
        if (add && add.value) {
          const item = add.closest('.le-market');
          item.querySelector('.le-market-goods').insertAdjacentHTML('beforeend', chip(add.value));
          add.querySelector(`option[value="${add.value}"]`)?.remove();
          add.value = '';
        }
        changed();
      });
      group.addEventListener('click', event => {
        const strike = event.target.closest('[data-good-remove]');
        if (!strike) return;
        const item = strike.closest('.le-market'), good = strike.closest('[data-good]').dataset.good;
        strike.closest('[data-good]').remove();
        item.querySelector('[data-market-add]').insertAdjacentHTML('beforeend',
          `<option value="${escapeHtml(good)}">${escapeHtml(LABEL.get(good) || good)}</option>`);
        changed();
      });
      node('le-realm-select').addEventListener('change', render);
      node('le-markets-keep').addEventListener('click', keep);
      node('le-markets-world').addEventListener('click', useWorlds);
      new MutationObserver(render).observe(node('le-realm-select'), {childList: true});
      return true;
    }

    const chip = good => `<span class="le-market-good" data-good="${escapeHtml(good)}">${escapeHtml(LABEL.get(good) || good)}
      <button type="button" class="icon-btn" data-good-remove aria-label="Strike ${escapeHtml(LABEL.get(good) || good)}">×</button></span>`;
    const chosen = () => {
      const value = node('le-realm-select')?.value;
      return (lore()?.realms || []).find(row => row.id === value || row.name === value) || null;
    };
    const marketsOf = realm => (lore()?.markets || []).filter(row => realm && row.realm_id === realm.id);

    function render() {
      if (!mount()) return;
      const realm = chosen(), rows = node('le-markets-rows');
      node('le-markets-keep').disabled = true;
      const markets = marketsOf(realm);
      node('le-markets-world').disabled = !markets.some(row => row.authored);
      if (!realm) { rows.innerHTML = ''; return; }
      if (lore() && !Array.isArray(lore().markets)) {
        rows.innerHTML = '<p class="side-note le-markets-none">This world has no markets yet. They open when it is divided into provinces, above.</p>';
        return;
      }
      if (!markets.length) {
        rows.innerHTML = `<p class="side-note le-markets-none">${escapeHtml(realm.name)} has no market town of its own; its towns trade at a neighbour's.</p>`;
        return;
      }
      rows.innerHTML = markets.map(row => {
        const goods = Object.keys(row.supply || {});
        const world = Object.keys(row.generated_supply || row.supply || {});
        return `<div class="le-market" data-market="${escapeHtml(row.id)}" data-world="${escapeHtml(world.join(' '))}"
                     data-generated-famous="${escapeHtml(row.generated_famous_for || '')}">
          <strong>${escapeHtml(row.name)}</strong> <span class="le-market-meta">${escapeHtml(row.tier || 'market')} · ${(row.towns || []).length} towns${row.authored ? ' · <em>yours</em>' : ''}</span>
          <label class="le-market-famous">Famous for <input type="text" maxlength="200" data-market-famous value="${escapeHtml(row.famous_for || '')}"
                 aria-label="What ${escapeHtml(row.name)} is famous for"></label>
          <div class="le-market-goods">${goods.map(chip).join('')}</div>
          <select data-market-add aria-label="Add a good to ${escapeHtml(row.name)}"><option value="">Add a good…</option>${GOODS
            .filter(([good]) => !goods.includes(good)).map(([good, label]) => `<option value="${good}">${escapeHtml(label)}</option>`).join('')}</select>
          <textarea rows="2" maxlength="2000" data-market-notes aria-label="Notes on ${escapeHtml(row.name)}"
                    placeholder="Its fairs, its guilds, what is smuggled through it">${escapeHtml(row.notes || '')}</textarea>
        </div>`;
      }).join('');
    }

    async function keep() {
      const realm = chosen();
      if (!realm) return;
      const rows = [...node('le-markets-rows').querySelectorAll('.le-market')].map(item => ({
        id: item.dataset.market,
        world: (item.dataset.world || '').split(' ').filter(Boolean),
        goods: [...item.querySelectorAll('[data-good]')].map(chipNode => chipNode.dataset.good),
        famous: item.querySelector('[data-market-famous]').value,
        generatedFamous: item.dataset.generatedFamous,
        notes: item.querySelector('[data-market-notes]').value,
      }));
      state.loreOverrides = state.loreOverrides || {};
      state.loreOverrides.markets = nextOverrides(state.loreOverrides.markets, rows);
      node('le-markets-keep').disabled = true;
      const name = realm.name;
      if (await save(`the markets of ${name}`)) { onChanged(); render(); status(`Kept as the markets of ${name}.`); }
    }

    async function useWorlds() {
      const realm = chosen();
      if (!realm) return;
      state.loreOverrides = state.loreOverrides || {};
      state.loreOverrides.markets = withoutMarkets(state.loreOverrides.markets, marketsOf(realm).map(row => row.id));
      const name = realm.name;
      if (await save(`going back to the world's markets for ${name}`)) {
        onChanged();
        render();
        status(`${name} has the world's markets again.`);
      }
    }

    return Object.freeze({mount, render});
  }

  return {create, nextOverrides, withoutMarkets, GOODS};
}));
