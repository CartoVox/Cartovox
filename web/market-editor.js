/* The markets of the realm chosen in the lore editor (world/markets.py):
   what each sells, what its towns are known for by name, what it is famous
   for, and notes. The world's goods come from the ground around each market
   (the species ranges and worked deposits); an author adds or strikes goods, and
   every market's prices are reckoned again from them when the edit is kept
   (a lore edit, markets.edits, so it survives rebuilds and undo). */
(function attachAtlasMarketEditor(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasMarketEditor = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function marketEditorModule() {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  /* world/markets.py GOODS, in the same order, each with its group (a unit
     test compares them); the picker shows them under CATEGORIES. */
  const GOODS = [
    ['grain', 'grain', 'staples'],
    ['rice', 'rice', 'staples'],
    ['fruit', 'fruit', 'staples'],
    ['dates', 'dates', 'staples'],
    ['dairy', 'cheese and preserved dairy', 'staples'],
    ['livestock', 'livestock', 'staples'],
    ['salt', 'salt', 'staples'],
    ['honey', 'honey', 'staples'],
    ['oil', 'olive oil', 'staples'],
    ['beer', 'ale and beer', 'drinks'],
    ['cider', 'cider', 'drinks'],
    ['rice_wine', 'rice wine', 'drinks'],
    ['mead', 'mead', 'drinks'],
    ['wine', 'wine', 'drinks'],
    ['spirits', 'spirits', 'drinks'],
    ['tea', 'tea', 'drinks'],
    ['coffee', 'coffee', 'drinks'],
    ['cacao', 'cacao', 'drinks'],
    ['wool', 'wool', 'textiles'],
    ['flax', 'flax', 'textiles'],
    ['hemp_rope', 'hemp and rope', 'textiles'],
    ['cotton', 'cotton', 'textiles'],
    ['linen', 'linen', 'textiles'],
    ['textiles', 'woven cloth', 'textiles'],
    ['dyed_cloth', 'dyed cloth', 'textiles'],
    ['silk', 'silk', 'textiles'],
    ['herbs', 'herbs and simples', 'spices'],
    ['sugar', 'sugar', 'spices'],
    ['spices', 'spices', 'spices'],
    ['pepper', 'pepper', 'spices'],
    ['cinnamon', 'cinnamon', 'spices'],
    ['cardamom', 'cardamom', 'spices'],
    ['vanilla', 'vanilla', 'spices'],
    ['cloves', 'cloves', 'spices'],
    ['nutmeg', 'nutmeg and mace', 'spices'],
    ['saffron', 'saffron', 'spices'],
    ['reeds', 'reeds and thatch', 'materials'],
    ['peat', 'cut peat for fuel', 'materials'],
    ['charcoal', 'charcoal', 'materials'],
    ['timber', 'timber', 'materials'],
    ['stone', 'building stone', 'materials'],
    ['resin', 'resin and pitch pine', 'materials'],
    ['coal', 'coal and coke', 'materials'],
    ['lumber', 'sawn lumber', 'materials'],
    ['hides', 'hides and leather', 'materials'],
    ['pitch', 'pitch and lamp oil', 'materials'],
    ['sulphur', 'sulphur', 'materials'],
    ['obsidian', 'obsidian', 'materials'],
    ['hardwoods', 'hardwoods', 'materials'],
    ['alum', 'alum', 'materials'],
    ['marble', 'marble', 'materials'],
    ['saltpetre', 'saltpetre', 'materials'],
    ['dyes', 'dyestuffs', 'materials'],
    ['rare_minerals', 'rare minerals and glass flux', 'materials'],
    ['phosphate', 'phosphate rock', 'materials'],
    ['potash', 'potash salts', 'materials'],
    ['limestone', 'limestone', 'materials'],
    ['mica', 'insulating mica', 'materials'],
    ['abrasives', 'mineral abrasives', 'materials'],
    ['lime', 'burnt lime', 'materials'],
    ['dressed_marble', 'dressed marble', 'materials'],
    ['cellulose', 'cellulose pulp', 'materials'],
    ['paper', 'paper', 'materials'],
    ['lead', 'lead', 'metals'],
    ['zinc', 'zinc', 'metals'],
    ['iron', 'iron and worked tools', 'metals'],
    ['copper', 'copper', 'metals'],
    ['tin', 'tin', 'metals'],
    ['bronze', 'bronze', 'metals'],
    ['steel', 'steel', 'metals'],
    ['mercury', 'quicksilver', 'metals'],
    ['silver', 'silver', 'metals'],
    ['bullion', 'silver and gold', 'metals'],
    ['gold', 'gold', 'metals'],
    ['garnet', 'garnets', 'gems'],
    ['amethyst', 'amethyst', 'gems'],
    ['amber', 'amber', 'gems'],
    ['turquoise', 'turquoise', 'gems'],
    ['opal', 'opals', 'gems'],
    ['jade', 'jade', 'gems'],
    ['emerald', 'emeralds', 'gems'],
    ['sapphire', 'sapphires', 'gems'],
    ['ruby', 'rubies', 'gems'],
    ['diamond', 'diamonds', 'gems'],
    ['fish', 'salt fish', 'sea'],
    ['shells', 'shells and shell goods', 'sea'],
    ['whale_oil', 'whale oil', 'sea'],
    ['coral', 'red coral', 'sea'],
    ['purple_dye', 'murex purple', 'sea'],
    ['pearls', 'pearls', 'sea'],
    ['horses', 'horses', 'luxuries'],
    ['tobacco', 'tobacco', 'luxuries'],
    ['furs', 'furs', 'luxuries'],
    ['incense', 'incense and gums', 'luxuries'],
    ['ivory', 'ivory', 'luxuries']
  ];
  const CATEGORIES = [
    ['staples', 'Staples'],
    ['drinks', 'Drinks'],
    ['textiles', 'Textiles'],
    ['spices', 'Spices'],
    ['materials', 'Materials'],
    ['metals', 'Metals'],
    ['gems', 'Gems'],
    ['sea', 'Sea goods'],
    ['luxuries', 'Luxuries']
  ];
  const LABEL = new Map(GOODS.map(([good, label]) => [good, label]));
  const CATEGORY = new Map(GOODS.map(([good, , category]) => [good, category]));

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
    return {...current, edits};
  }

  function withoutMarkets(current, ids) {
    const drop = new Set(ids.map(String));
    return {...current, edits: Object.fromEntries(Object.entries(current?.edits || {}).filter(([id]) => !drop.has(id)))};
  }

  /* world/markets.py NOT_TRADED and catch_note, in the same words: where a
     town's specialty that comes out of the sea is traded when its own
     market lies inland -- landed at a coastal market (landing_paths), at
     the town itself and carried inland (carried_inland), or at none
     (unlanded_catch) -- and '' for any other specialty. */
  const NOT_TRADED = 'not traded: no market is within reach of its town by recorded route';
  const ENGLISH_CATCH = {
    notTraded: () => NOT_TRADED,
    carried: town => `landed at ${town} and carried inland`,
    landed: market => `landed at ${market}`,
  };
  /* The same notes as the editor shows them, in the reader's language: the
     English above stays the words every output shares. */
  const SAID_CATCH = {
    notTraded: () => t('not traded: no market is within reach of its town by recorded route'),
    carried: town => t('landed at {town} and carried inland', {town}),
    landed: market => t('landed at {market}', {market}),
  };
  function catchNote(item, markets, words = ENGLISH_CATCH) {
    const town = String(item?.settlement || ''), good = item?.good;
    const rows = markets || [];
    const holds = (row, field) => Object.prototype.hasOwnProperty.call(row?.[field] || {}, town);
    const unlanded = rows.find(row => holds(row, 'unlanded_catch'));
    if ((unlanded?.unlanded_catch[town] || []).includes(good)) return words.notTraded();
    const carried = rows.find(row => holds(row, 'carried_inland'));
    if ((carried?.carried_inland[town] || []).includes(good)) {
      return words.carried(String(item?.settlement_name || town));
    }
    const landing = rows.find(row => holds(row, 'landing_paths'));
    const caught = ((landing?.goods_evidence || {})[good] || []).some(entry => entry?.settlement === town);
    return landing && caught ? words.landed(landing.name) : '';
  }

  /* ``own``: the world's own goods (lore.own_goods, world/deposit_edits.py). */
  /* A listed good's name in the reader's language; the author's own good
     by the name they gave it. */
  const goodName = (good, own = []) => (LABEL.has(good) ? t(LABEL.get(good))
    : own.find(row => row.id === good)?.name || good);

  function priceText(good, price, own = []) {
    const mine = own.find(row => row.id === good);
    const name = goodName(good, own);
    const quote = price?.suggested_currency;
    const unpriced = price?.price == null ? t('unpriced (no recorded route)') : t('unpriced (author must define a lot)');
    if (quote) {
      return t('{good}: {price}', {good: name, price: t('{amount} per {basis}', {
        amount: quote.amount == null ? unpriced : `${quote.amount} ${quote.name}`, basis: quote.basis})});
    }
    if (price?.price == null) return t('{good}: {price}', {good: name, price: t('unpriced (no recorded route)')});
    const word = t(price.word ? `${price.word}|price` : '');
    return t('{good}: {price}', {good: name, price: mine?.unit
      ? t('{price} relative index per {unit} ({word})', {price: price.price, unit: mine.unit, word})
      : t('{price} relative index ({word})', {price: price.price, word})});
  }

  function create({document: doc, state, escapeHtml, save, changed: onChanged = () => {}, fetch: request = null}) {
    const node = id => doc.getElementById(id);
    const stored = globalThis.AtlasHelpers?.rowDrafts?.(state);
    let mounted = false;
    let townDrafts = {}, currentTown = '', saving = false;
    const lore = () => state.activeWorldData?.lore || null;
    const status = (text, values) => { const line = node('le-markets-status'); if (line) line.textContent = t(text, values); };
    /* The listed goods, then the world's own (lore.own_goods: an author's
       goods, defined in the Deposits panel, world/deposit_edits.py). */
    const own = () => (Array.isArray(lore()?.own_goods) ? lore().own_goods : []);
    const allGoods = () => [...GOODS, ...own().map(row => [row.id, row.name, row.group])];
    const labelOf = good => goodName(good, own());
    const categoryOf = good => CATEGORY.get(good) || own().find(row => row.id === good)?.group || '';

    function mount() {
      if (mounted) return true;
      const anchor = node('le-regiments') || node('le-provinces') || node('le-realm-select')?.closest('.le-group');
      if (!anchor) return false;
      mounted = true;
      const group = doc.createElement('div');
      group.className = 'le-group le-markets';
      group.id = 'le-markets';
      group.innerHTML = `
        <label data-i18n="Markets of the chosen realm">Markets of the chosen realm</label>
        <p class="side-note" data-i18n="Relative price estimates follow available routes. Production and demand are not measured.">Relative price estimates follow available routes. Production and demand are not measured.</p>
        <details class="le-market"><summary data-i18n="World currency for suggested prices">World currency for suggested prices</summary>
          <p class="side-note" data-i18n="Author calibration of relative route estimates, not a monetary economy. Your currency lore stays separate. Define a lot for each good before its suggested amount is available.">Author calibration of relative route estimates, not a monetary economy. Your currency lore stays separate. Define a lot for each good before its suggested amount is available.</p>
          <label data-i18n="Currency unit name">Currency unit name<input id="le-currency-name" maxlength="60" placeholder="e.g. silver crowns" data-i18n-attrs="placeholder"></label>
          <label data-i18n="Currency units per relative index">Currency units per relative index<input id="le-currency-scale" type="number" min="0.0001" max="1000000" step="0.001" value="1"></label>
          <p class="side-note" data-i18n="Leave the currency name blank to return to relative indices. Changing a lot label does not model quantity conversion.">Leave the currency name blank to return to relative indices. Changing a lot label does not model quantity conversion.</p>
          <details><summary data-i18n="Per-good price lots">Per-good price lots</summary><div id="le-currency-bases"></div></details>
        </details>
        <div id="le-markets-rows" class="le-markets-rows"></div>
        <details open class="le-market" id="le-town-specialties">
          <summary data-i18n="Town specialties">Town specialties</summary>
          <p class="side-note" data-i18n="Author narrative. Goods, production, sea catch and routes keep their modelled evidence.">Author narrative. Goods, production, sea catch and routes keep their modelled evidence.</p>
          <label data-i18n="Town">Town<select id="le-specialty-town" aria-label="Town specialty settlement" data-i18n-attrs="aria-label"></select></label>
          <div id="le-specialty-fields"></div>
        </details>
        <div class="lore-section-footer">
          <div class="btn-row">
            <button type="button" id="le-markets-keep" class="btn btn-primary btn-sm" disabled data-i18n="Keep markets and specialties">Keep markets and specialties</button>
            <button type="button" id="le-markets-world" class="btn btn-ghost btn-sm" data-i18n="Use the world&#x27;s markets">Use the world's markets</button>
          </div>
          <p id="le-markets-status" class="side-note" role="status"></p>
        </div>`;
      anchor.after(group);
      const changed = target => {
        unkept();
        const row = target?.closest?.('[data-market]');
        if (!row) { storeWorldDrafts(); return; }
        stored?.note(target);
        const goods = goodsOf(row);
        stored?.put(`${row.dataset.draftRow}/goods`, goods.join(' ') === row.dataset.goods ? undefined : goods);
      };
      group.addEventListener('input', event => { if (!event.target.matches('[data-market-add]')) changed(event.target); });
      group.addEventListener('change', event => {
        if (event.target.id === 'le-specialty-town') return;
        const add = event.target.closest('[data-market-add]');
        if (add && add.value) {
          const item = add.closest('.le-market');
          item.querySelector('.le-market-goods').insertAdjacentHTML('beforeend', chip(add.value));
          add.querySelector(`option[value="${add.value}"]`)?.remove();
          add.value = '';
        }
        changed(event.target);
      });
      group.addEventListener('click', event => {
        const prices = event.target.closest('[data-market-price-list]');
        if (prices) {
          globalThis.AtlasPriceList?.open({ document: doc, market: prices.dataset.marketPriceList,
            name: prices.closest('.le-market')?.querySelector('h4')?.textContent || '' });
          return;
        }
        const strike = event.target.closest('[data-good-remove]');
        if (!strike) return;
        const item = strike.closest('.le-market'), good = strike.closest('[data-good]').dataset.good;
        strike.closest('[data-good]').remove();
        const picker = item.querySelector('[data-market-add]');
        const group = picker.querySelector(`optgroup[data-category="${categoryOf(good)}"]`) || picker;
        group.insertAdjacentHTML('beforeend',
          `<option value="${escapeHtml(good)}">${escapeHtml(labelOf(good))}</option>`);
        changed(item);
      });
      // The currency and town specialties are the world's, not the realm's:
      // choosing another realm keeps their unkept edits.
      node('le-realm-select').addEventListener('change', () => render({keepWorldDrafts: true}));
      node('le-markets-keep').addEventListener('click', keep);
      node('le-markets-world').addEventListener('click', useWorlds);
      node('le-specialty-town').addEventListener('change', () => { rememberTown(); currentTown = node('le-specialty-town').value; renderTown(); });
      node('le-specialty-fields').addEventListener('click', event => {
        if (!event.target.closest('[data-specialty-default]') || saving) return;
        delete townDrafts[currentTown]; renderTown(); changed();
      });
      new MutationObserver(render).observe(node('le-realm-select'), {childList: true});
      return true;
    }

    const chip = good => `<span class="le-market-good" data-good="${escapeHtml(good)}">${escapeHtml(labelOf(good))}
      <button type="button" class="icon-btn" data-good-remove aria-label="${escapeHtml(t('Strike {good}', {good: labelOf(good)}))}">×</button></span>`;
    const chosen = () => {
      const value = node('le-realm-select')?.value;
      return (lore()?.realms || []).find(row => row.id === value || row.name === value) || null;
    };
    /* The picker's goods under their groups (drinks, textiles, spices ...). */
    const picker = goods => CATEGORIES.map(([category, heading]) => {
      const options = allGoods().filter(([good, , group]) => group === category && !goods.includes(good))
        .map(([good, label]) => `<option value="${good}">${escapeHtml(LABEL.has(good) ? t(label) : label)}</option>`).join('');
      return `<optgroup label="${escapeHtml(t(heading))}" data-category="${category}">${options}</optgroup>`;
    }).join('');
    /* What the market's towns are known for, by name (world/markets.py
       specialties): read-only, drawn from the ground; striking the good
       above takes its specialties with it when the edit is kept. A sea
       catch of a coastal town is held where it is landed, or by no market
       when it is landed at the town and carried inland or not traded, and
       says so (catchNote). */
    const known = row => {
      const items = (row.specialties || []).slice(0, 6);
      if (!items.length) return '';
      const markets = lore()?.markets || [];
      return `<ul class="le-market-known" aria-label="${escapeHtml(t('What the towns of {name} are known for', {name: row.name}))}">${items
        .map(item => {
          const caught = catchNote(item, markets, SAID_CATCH);
          return `<li data-specialty="${escapeHtml(item.good)}"><strong>${escapeHtml(item.name || '')}</strong>${caught
            ? ` <span class="le-market-meta" data-specialty-catch>(${escapeHtml(caught)})</span>` : ''}${item.description
            ? ` <span class="le-market-meta">— ${escapeHtml(item.description)}</span>` : ''}</li>`;
        }).join('')}${
        (row.specialties || []).length > items.length
          ? `<li class="le-market-meta">${escapeHtml(t('and {count} more', {count: (row.specialties || []).length - items.length}))}</li>` : ''}</ul>`;
    };
    const marketsOf = realm => (lore()?.markets || []).filter(row => realm && row.realm_id === realm.id);

    function rememberTown() {
      const name = node('le-specialty-fields')?.querySelector('[data-town-specialty-name]');
      const description = node('le-specialty-fields')?.querySelector('[data-town-specialty-description]');
      if (!currentTown || !name) return;
      if (name.value.trim() || description.value.trim()) townDrafts[currentTown] = {name: name.value.trim(), description: description.value.trim()};
      else delete townDrafts[currentTown];
    }
    function renderTown() {
      const fields = node('le-specialty-fields'), entry = townDrafts[currentTown] || {};
      if (!currentTown) { fields.innerHTML = '<p class="side-note" data-i18n="No settlements are recorded.">No settlements are recorded.</p>'; return; }
      const generated = (lore()?.markets || []).flatMap(row => row.specialties || []).find(item => item.settlement === currentTown);
      const caught = generated ? catchNote(generated, lore()?.markets || [], SAID_CATCH) : '';
      fields.innerHTML = `<p class="side-note">${escapeHtml(t('Generated suggestion: {name}', {name: generated?.name || t('None recorded')}))}${caught ? ` (${escapeHtml(caught)})` : ''}</p>
        <label data-i18n="Authored specialty">Authored specialty<input type="text" maxlength="200" data-town-specialty-name aria-label="Authored town specialty" value="${escapeHtml(entry.name || '')}" placeholder="Leave blank to use the generated suggestion" data-i18n-attrs="aria-label placeholder"></label>
        <label data-i18n="Description">Description<textarea rows="2" maxlength="2000" data-town-specialty-description aria-label="Town specialty description" data-i18n-attrs="aria-label">${escapeHtml(entry.description || '')}</textarea></label>
        <button type="button" class="btn btn-ghost btn-sm" data-dossier-edit="cities:${escapeHtml(currentTown)}" data-section="market">${escapeHtml(t('Edit all fields'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" data-specialty-default data-i18n="Use generated specialty">Use generated specialty</button>`;
    }

    const unkept = () => { node('le-markets-keep').disabled = false; status('Not kept yet.'); };
    const goodsOf = item => [...item.querySelectorAll('[data-good]')].map(chipNode => chipNode.dataset.good);
    const savedTowns = () => state.loreOverrides?.markets?.town_specialties || {};
    /* The currency as typed, and only the towns that differ from the saved
       ones, so a town kept elsewhere meanwhile is not taken back. */
    function storeWorldDrafts() {
      if (!stored) return;
      const {currency, towns} = worldDrafts(), saved = savedTowns();
      const differ = [...new Set([...Object.keys(towns), ...Object.keys(saved)])]
        .filter(id => JSON.stringify(towns[id]) !== JSON.stringify(saved[id]));
      stored.put('markets/world', {currency, towns: Object.fromEntries(differ.map(id => [id, towns[id] || null]))});
    }
    function storedWorldDrafts() {
      const kept = stored?.get('markets/world');
      if (!kept) return null;
      const towns = JSON.parse(JSON.stringify(savedTowns()));
      for (const [id, entry] of Object.entries(kept.towns || {})) { if (entry) towns[id] = entry; else delete towns[id]; }
      return {currency: kept.currency, towns};
    }

    /* Unkept currency and town-specialty edits, when there are any. */
    function worldDrafts() {
      if (!mounted || node('le-markets-keep').disabled) return null;
      rememberTown();
      return {currency: {name: node('le-currency-name').value, per_index: node('le-currency-scale').value,
                         bases: Object.fromEntries([...node('le-currency-bases').querySelectorAll('[data-currency-basis]')]
                           .map(input => [input.dataset.currencyBasis, input.value]))},
              towns: JSON.parse(JSON.stringify(townDrafts))};
    }

    function render({keepWorldDrafts = false, detailRead = false} = {}) {
      if (!mount()) return;
      // The world record leaves the markets out; they are read the first
      // time this opens, and the rows drawn once they arrive.
      const Helpers = globalThis.AtlasHelpers;
      if (!detailRead && request && Helpers && state.activeWorldData?.lore_deferred?.includes('markets')) {
        const world = state.activeWorldData;
        return Helpers.loreDetail(state, {fetch: request})
          .catch(error => console.warn('The world’s markets could not be read:', error))
          .finally(() => { if (state.activeWorldData === world) render({keepWorldDrafts, detailRead: true}); });
      }
      const drafts = (keepWorldDrafts && worldDrafts()) || storedWorldDrafts();
      const realm = chosen(), rows = node('le-markets-rows');
      const currency = drafts?.currency || state.loreOverrides?.markets?.currency || {};
      node('le-currency-name').value = currency.name || '';
      node('le-currency-scale').value = currency.per_index || 1;
      node('le-currency-bases').innerHTML = allGoods().map(([good]) => {
        const label = labelOf(good);
        return `<label>${escapeHtml(t('{good} · price per', {good: label}))}<input data-currency-basis="${escapeHtml(good)}"
          maxlength="100" aria-label="${escapeHtml(t('Price basis for {good}', {good: label}))}"
          value="${escapeHtml(currency.bases?.[good] || '')}" placeholder="e.g. 1 kg, 1 animal, 1 roll of 10 m" data-i18n-attrs="placeholder"></label>`;
      }).join('');
      townDrafts = drafts ? drafts.towns : JSON.parse(JSON.stringify(state.loreOverrides?.markets?.town_specialties || {}));
      const names = state.activeWorldData?.summary?.names?.cities || {};
      const ids = [...new Set([...Object.keys(names), ...(lore()?.markets || []).flatMap(row => [row.settlement, ...(row.towns || [])]), ...Object.keys(townDrafts)])].filter(Boolean);
      ids.sort((a, b) => String(names[a] || a).localeCompare(String(names[b] || b)));
      node('le-specialty-town').innerHTML = ids.map(id => `<option value="${escapeHtml(id)}">${escapeHtml(names[id] || id)} (${escapeHtml(id)})</option>`).join('');
      currentTown = ids.includes(currentTown) ? currentTown : ids[0] || '';
      node('le-specialty-town').value = currentTown; renderTown();
      node('le-markets-keep').disabled = !drafts;
      if (drafts) status('Not kept yet.');
      const markets = marketsOf(realm);
      node('le-markets-world').disabled = !markets.some(row => row.authored);
      if (!realm) { rows.innerHTML = ''; return; }
      if (lore() && !Array.isArray(lore().markets)) {
        rows.innerHTML = '<p class="side-note le-markets-none" data-i18n="No markets until the world has provinces.">No markets until the world has provinces.</p>';
        return;
      }
      if (!markets.length) {
        rows.innerHTML = `<p class="side-note le-markets-none">${escapeHtml(t('No local market is recorded for {name}.', {name: realm.name}))}</p>`;
        return;
      }
      rows.innerHTML = markets.map(row => {
        const saved = Object.keys(row.supply || {});
        const goods = stored?.get(`market:${row.id}/goods`) || saved;
        const world = Object.keys(row.generated_supply || row.supply || {});
        return `<div class="le-market" data-market="${escapeHtml(row.id)}" data-draft-row="market:${escapeHtml(row.id)}" data-goods="${escapeHtml(saved.join(' '))}" data-world="${escapeHtml(world.join(' '))}"
                     data-generated-famous="${escapeHtml(row.generated_famous_for || '')}">
          <header class="le-market-head"><h4>${escapeHtml(row.name)}</h4>
            <button type="button" class="btn btn-ghost btn-sm" data-dossier-edit="cities:${escapeHtml(row.settlement)}" data-section="market">${escapeHtml(t('Edit all fields'))}</button>
            <span class="le-market-meta">${escapeHtml(row.authored ? t('Modelled · includes your edits') : t('Modelled potential'))}</span>
            ${globalThis.AtlasPriceList ? `<button type="button" class="btn btn-ghost btn-sm" data-market-price-list="${escapeHtml(row.id)}"
              title="This market's goods and a traveller's costs in the realm's own coins" data-i18n="Coins and prices" data-i18n-attrs="title">Coins and prices</button>` : ''}</header>
          <p class="le-market-meta">${escapeHtml(row.tier || 'market')} · ${escapeHtml(t('{count} towns', {count: (row.towns || []).length}))}</p>
          <label class="le-market-famous" data-i18n="Famous for">Famous for <input type="text" maxlength="200" data-draft="famous" data-market-famous value="${escapeHtml(row.famous_for || '')}"
                 aria-label="${escapeHtml(t('What {name} is famous for', {name: row.name}))}"></label>
          <fieldset class="lore-card-goods"><legend data-i18n="Potential goods">Potential goods</legend>
            <div class="le-market-goods">${goods.map(chip).join('')}</div>
            ${known(row)}
            <label data-i18n="Add a good">Add a good<select data-market-add aria-label="${escapeHtml(t('Add a good to {name}', {name: row.name}))}"><option value="" data-i18n="Add a good">Add a good</option>${picker(goods)}</select></label>
          </fieldset>
          <details class="le-market-meta"><summary>${escapeHtml(row.currency ? t('Suggested prices in your currency') : t('Relative price indices'))}</summary>
            <p data-i18n="Author calibration of route estimates; output, demand and monetary prices are not measured.">Author calibration of route estimates; output, demand and monetary prices are not measured.</p>
            ${(Object.entries(row.prices || {})).map(([good, price]) => `<p>${escapeHtml(priceText(good, price, own()))}</p>`).join('')}
          </details>
          <details class="le-market-meta"><summary data-i18n="Evidence and assumptions">Evidence and assumptions</summary>
            <p data-i18n="Goods come from local habitats, worked deposits and settlement descriptions where available. Craft knowledge is assumed; output, labour, demand and shipments are not measured.">Goods come from local habitats, worked deposits and settlement descriptions where available. Craft knowledge is assumed; output, labour, demand and shipments are not measured.</p>
            ${row.provenance?.ground_evidence?.sampling_version >= 2 ? `<p>${escapeHtml(t('Habitat readings use cell centres within {land} km on land, or {sea} km at sea for ports. Small habitats between samples and travel access are not resolved.', {land: String(row.provenance.ground_evidence.land_radius_km), sea: String(row.provenance.ground_evidence.sea_radius_km)}))}</p>` : ''}
            <p>${escapeHtml(row.market_connections != null ? t('Towns bring their goods to the market they reach most cheaply along recorded routes, and every good, its own towns’ too, is priced along the route to its nearest maker; a town with no route is listed, its goods unpriced. Travel costs assume sea routes cost half as much per kilometre as roads.') : t('This saved market uses straight-line access estimates; mapped connectivity is unverified.'))}</p>
            ${(row.provenance?.ground_evidence?.missing || []).length ? `<p>${escapeHtml(t('Missing evidence: {items}.', {items: row.provenance.ground_evidence.missing.join(', ')}))}</p>` : ''}
          </details>
          <label data-i18n="Market notes">Market notes<textarea rows="2" maxlength="2000" data-draft="notes" data-market-notes aria-label="${escapeHtml(t('Notes on {name}', {name: row.name}))}"
                    placeholder="Its fairs, its guilds, what is smuggled through it" data-i18n-attrs="placeholder">${escapeHtml(row.notes || '')}</textarea></label>
        </div>`;
      }).join('');
      const struck = [...rows.querySelectorAll('[data-market]')].some(item => goodsOf(item).join(' ') !== item.dataset.goods);
      if (stored?.restore(rows) || struck) unkept();
    }

    async function keep() {
      const realm = chosen();
      if (saving) return;
      rememberTown();
      if (Object.values(townDrafts).some(entry => !entry.name)) { status('Give each authored specialty a name, or use the generated specialty.'); return; }
      const rows = [...node('le-markets-rows').querySelectorAll('.le-market')].map(item => ({
        id: item.dataset.market,
        world: (item.dataset.world || '').split(' ').filter(Boolean),
        goods: goodsOf(item),
        famous: item.querySelector('[data-market-famous]').value,
        generatedFamous: item.dataset.generatedFamous,
        notes: item.querySelector('[data-market-notes]').value,
      }));
      state.loreOverrides = state.loreOverrides || {};
      const currencyName = node('le-currency-name').value.trim();
      const scale = Number(node('le-currency-scale').value);
      if (currencyName && (!Number.isFinite(scale) || scale < 0.0001 || scale > 1000000)) { status('Currency units per index must be between 0.0001 and 1000000.'); return; }
      const currency = currencyName ? {name: currencyName, per_index: scale, bases: Object.fromEntries([...node('le-currency-bases').querySelectorAll('[data-currency-basis]')].filter(input => input.value.trim()).map(input => [input.dataset.currencyBasis, input.value.trim()]))} : {};
      const previous = state.loreOverrides.markets;
      state.loreOverrides.markets = nextOverrides(state.loreOverrides.markets, rows);
      state.loreOverrides.markets.currency = currency;
      if (Object.keys(townDrafts).length) state.loreOverrides.markets.town_specialties = JSON.parse(JSON.stringify(townDrafts));
      else delete state.loreOverrides.markets.town_specialties;
      saving = true;
      const controls = [...node('le-markets').querySelectorAll('input,textarea,select,button'), node('le-realm-select')]
        .filter(Boolean).map(control => [control, control.disabled]);
      controls.forEach(([control]) => { control.disabled = true; });
      node('le-markets-keep').disabled = true;
      const name = realm?.name || 'this world';
      let kept = false;
      try {
        if (await save(`markets and town specialties of ${name}`)) { kept = true; stored?.forget(node('le-markets-rows')); stored?.put('markets/world', undefined); onChanged(); render(); status('Kept as the markets of {name}. Town specialties kept.', {name: realm?.name || t('this world')}); }
        else { state.loreOverrides.markets = previous; node('le-markets-keep').disabled = false; status('Could not keep these edits. Your draft is still here.'); }
      } finally {
        saving = false;
        controls.forEach(([control, disabled]) => {
          if (control.isConnected && !(kept && ['le-markets-keep', 'le-markets-world'].includes(control.id))) control.disabled = disabled;
        });
      }
    }

    async function useWorlds() {
      const realm = chosen();
      if (!realm || saving) return;
      state.loreOverrides = state.loreOverrides || {};
      const previous = state.loreOverrides.markets;
      state.loreOverrides.markets = withoutMarkets(state.loreOverrides.markets, marketsOf(realm).map(row => row.id));
      const name = realm.name;
      saving = true;
      const controls = [...node('le-markets').querySelectorAll('input,textarea,select,button'), node('le-realm-select')]
        .filter(Boolean).map(control => [control, control.disabled]);
      controls.forEach(([control]) => { control.disabled = true; });
      let restored = false;
      try {
        if (await save(`going back to the world's markets for ${name}`)) {
          restored = true;
          stored?.forget(node('le-markets-rows'));
          onChanged();
          render();
          status("{name} has the world's markets again.", {name});
        } else {
          state.loreOverrides.markets = previous;
          status('Could not restore the markets. Your specialties are unchanged.');
        }
      } finally {
        saving = false;
        controls.forEach(([control, disabled]) => {
          if (control.isConnected && !(restored && ['le-markets-keep', 'le-markets-world'].includes(control.id))) control.disabled = disabled;
        });
      }
    }

    return Object.freeze({mount, render});
  }

  return {create, nextOverrides, withoutMarkets, catchNote, priceText, NOT_TRADED, GOODS, CATEGORIES};
}));
