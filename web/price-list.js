/* A market's price list in its realm's own coins (world/coinage.py), opened
   from a market in the lore editor's Markets. It shows the realm's coins
   (their metal, what each is worth in the next, their names' meanings), a
   cartload of every good the market sells with the model's word for it,
   and what a traveller pays there. It downloads as Markdown or CSV. An
   authoring scale: nothing is saved. */
(function attachAtlasPriceList(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasPriceList = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function priceListModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  // Text the server sends with its message beside it (world/ui_text.py).
  const sayAll = value => globalThis.AtlasInterfaceLanguage?.sayAll?.(value) ?? value;
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
  const FILES = Object.freeze([['md', 'Markdown'], ['csv', 'CSV table']]);

  // The app's state is a script-level binding in app.js, not a property of
  // the window; a test page may set it on globalThis instead.
  const activeWorldId = () => (typeof state !== 'undefined' ? state : globalThis.state)?.activeWorldId || '';

  let host = null;
  let view = null;
  let version = 0;

  function listUrl(worldId, market, format = '') {
    const query = new URLSearchParams({ market: String(market), ...(format ? { format } : {}) });
    return `/api/worlds/${encodeURIComponent(worldId)}/price-list${format ? '/file' : ''}?${query}`;
  }

  function node(id) {
    return host?.querySelector(`#${id}`);
  }

  function status(text) {
    const el = node('price-list-status');
    if (el) el.textContent = text;
  }

  function build(doc) {
    if (host?.isConnected) return host;
    host = doc.createElement('dialog');
    host.id = 'price-list';
    host.className = 'society-dialog price-list';
    host.setAttribute('aria-labelledby', 'price-list-title');
    host.innerHTML = `<div class="modal-head"><div><span class="eyebrow" data-i18n="Coins and prices">${escape(t('Coins and prices'))}</span>
      <h2 id="price-list-title"></h2></div>
      <button type="button" class="close-modal" data-panel-close aria-label="${escape(t('Close coins and prices'))}" data-i18n-attrs="aria-label">&times;</button></div>
      <div class="modal-body society-body" id="price-list-body" tabindex="-1"></div>
      <div class="modal-foot society-actions"><span data-i18n="Download">${escape(t('Download'))}</span>
        ${FILES.map(([format, label]) => `<button type="button" class="btn btn-ghost btn-sm" data-price-file="${format}">${escape(t(label))}</button>`).join('')}
        <p id="price-list-status" role="status" aria-live="polite"></p></div>`;
    (doc.getElementById('app') || doc.body).append(host);
    host.querySelector('[data-panel-close]').addEventListener('click', () => host.close());
    host.addEventListener('click', event => {
      const file = event.target.closest?.('[data-price-file]');
      if (file) download(file.dataset.priceFile);
    });
    return host;
  }

  function render() {
    const body = node('price-list-body');
    const sheet = view?.sheet && sayAll(view.sheet);
    if (!body || !sheet) return;
    const purse = sheet.coinage;
    const coin = row => `<tr><th scope="row">${escape(row.name)}</th><td>${escape(row.describe)}</td>
      <td class="society-num">${row.of_next ? escape(t('{count} to the next', { count: row.of_next })) : escape(t('the smallest'))}</td>
      <td class="side-note">${row.meaning ? `“${escape(row.meaning)}”` : ''}</td></tr>`;
    // A good of the author's own is sold by its own unit (world/coinage.py).
    const good = row => `<tr><td>${escape(row.unit ? t('{good} (per {unit})', { good: row.label, unit: row.unit }) : row.label)}</td><td class="society-num">${escape(row.price)}</td>
      <td>${escape(t(row.word))}</td><td class="side-note">${escape(row.from)}</td></tr>`;
    const author = purse.author_currency || {};
    body.innerHTML = `<p class="side-note">${escape(sheet.caveat)}</p>
      <h3>${escape(t('Coins of {realm}', { realm: purse.realm.name }))}</h3>
      <div class="society-table"><table><tbody>${purse.coins.map(coin).join('')}</tbody></table></div>
      ${author.currency_system ? `<p>${escape(t('Your currency: {text}', { text: author.currency_system }))}</p>` : ''}
      ${author.world_currency ? `<p class="side-note">${escape(t('Your world currency, {name}, still prices goods in the market cards.', { name: author.world_currency.name }))}</p>` : ''}
      <p>${escape(sheet.basis)}</p>
      <h3 data-i18n="Goods, by the cartload">${escape(t('Goods, by the cartload'))}</h3>
      <div class="society-table"><table><thead><tr><th data-i18n="Good">${escape(t('Good'))}</th><th data-i18n="Price">${escape(t('Price'))}</th>
        <th data-i18n="Here">${escape(t('Here'))}</th><th data-i18n="From">${escape(t('From'))}</th></tr></thead>
        <tbody>${sheet.goods.map(good).join('')}</tbody></table></div>
      <h3 data-i18n="A traveller pays">${escape(t('A traveller pays'))}</h3>
      <div class="society-table"><table><tbody>${sheet.costs.map(row => `<tr><td>${escape(row.what)}</td>
        <td class="society-num">${escape(row.price)}</td></tr>`).join('')}</tbody></table></div>`;
  }

  async function load() {
    const token = ++version;
    status(t('Reading the market…'));
    try {
      const response = await view.fetch(listUrl(view.worldId, view.market));
      const body = await response.json().catch(() => ({}));
      if (token !== version) return;
      if (!response.ok) throw new Error(body.error || t('The price list could not be made'));
      view.sheet = body;
      node('price-list-title').textContent = body.market?.name || view.name || view.market;
      render();
      status('');
    } catch (error) {
      if (token === version) status(error.message);
    }
  }

  async function download(format) {
    if (!view?.sheet) return;
    status(t('Preparing the download…'));
    try {
      const response = await view.fetch(listUrl(view.worldId, view.market, format));
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.error || t('The download could not be made'));
      }
      const Helpers = globalThis.AtlasHelpers;
      Helpers.saveBlob(await response.blob(), `${Helpers.safeFilename(`${view.sheet.market.name} — ${t('Coins and prices')}`)}.${format}`,
        { document: host.ownerDocument });
      status(t('Downloaded.'));
    } catch (error) {
      status(error.message);
    }
  }

  /* Opens the list on a market: { document, fetch, worldId, market, name? }. */
  function open(options = {}) {
    const doc = options.document || globalThis.document;
    const worldId = options.worldId || activeWorldId();
    if (!doc || !worldId || !options.market) return null;
    build(doc);
    view = { worldId, market: options.market, name: options.name || '', sheet: null,
      fetch: options.fetch || ((...args) => globalThis.fetch(...args)) };
    node('price-list-title').textContent = view.name || view.market;
    node('price-list-body').innerHTML = '';
    if (!host.open) host.showModal?.();
    load();
    return host;
  }

  return { open, listUrl };
}));
