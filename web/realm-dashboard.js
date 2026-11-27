/* A realm's dashboard (world/realm_dashboard.py): its people, ages and
   classes, its grain and army, its trade ledger and how its speech shifts
   from town to town, opened from a realm's dossier and the Nations panel.
   The charts are drawn by the server in the reader's language; the dialog
   is built here on first use and nothing it shows is saved. */
(function attachAtlasRealmDashboard(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasRealmDashboard = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function realmDashboardModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const sayAll = value => globalThis.AtlasInterfaceLanguage?.sayAll?.(value) ?? value;
  const language = () => globalThis.__atlasInterfaceLanguage?.language?.() || 'en';
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
  const VIEWS = Object.freeze({
    people: ['People', ['people', 'ages', 'classes']],
    grain: ['Grain and the army', ['grain']],
    trade: ['Trade ledger', ['trade']],
    speech: ['Dialects and isoglosses', ['speech', 'words']],
  });
  const FILES = Object.freeze([['pdf', 'PDF'], ['svg', 'SVG'], ['md', 'Markdown']]);

  let host = null;
  let current = null;
  let version = 0;

  function base(realm) {
    return `/api/worlds/${encodeURIComponent(realm.worldId)}/realm-dashboard`;
  }

  function fileUrl(realm, format, part = '') {
    return `${base(realm)}/file?realm=${encodeURIComponent(realm.key)}&format=${format}&lang=${encodeURIComponent(language())}${part ? `&part=${part}` : ''}`;
  }

  function build(doc) {
    if (host?.isConnected) return host;
    host = doc.createElement('dialog');
    host.id = 'realm-dashboard';
    host.className = 'realm-dashboard';
    host.setAttribute('aria-labelledby', 'realm-dashboard-title');
    host.innerHTML = `<div class="modal-head realm-dashboard-head"><div><span class="eyebrow" data-i18n="Realm dashboard">${escape(t('Realm dashboard'))}</span>
      <h2 id="realm-dashboard-title"></h2></div>
      <button type="button" class="close-modal" data-panel-close aria-label="${escape(t('Close realm dashboard'))}" data-i18n-attrs="aria-label">&times;</button></div>
      <div class="realm-dashboard-tabs" role="tablist">${Object.entries(VIEWS).map(([key, [label]]) =>
        `<button type="button" role="tab" class="btn btn-ghost btn-sm" data-realm-dashboard-view="${key}" data-i18n="${escape(label)}">${escape(t(label))}</button>`).join('')}</div>
      <div class="modal-body realm-dashboard-body" id="realm-dashboard-body" tabindex="-1"></div>
      <div class="modal-foot realm-dashboard-foot"><span data-i18n="Download">${escape(t('Download'))}</span><span>${FILES.map(([format, label]) =>
        `<button type="button" class="btn btn-ghost btn-sm" data-realm-dashboard-file="${format}" data-i18n="${escape(label)}">${escape(t(label))}</button>`).join('')}</span>
      <p id="realm-dashboard-status" role="status" aria-live="polite"></p></div>`;
    (doc.getElementById('app') || doc.body).append(host);
    host.querySelector('[data-panel-close]').addEventListener('click', () => host.close());
    host.addEventListener('click', event => {
      const tab = event.target.closest?.('[data-realm-dashboard-view]');
      if (tab && current) { show(tab.dataset.realmDashboardView); return; }
      const file = event.target.closest?.('[data-realm-dashboard-file]');
      if (file && current) download(file.dataset.realmDashboardFile);
    });
    return host;
  }

  function status(text) {
    const el = host?.querySelector('#realm-dashboard-status');
    if (el) el.textContent = text;
  }

  function list(items) {
    const rows = items.filter(Boolean);
    return rows.length ? `<ul class="realm-dashboard-notes">${rows.map(item => `<li>${escape(item)}</li>`).join('')}</ul>` : '';
  }

  /* What sits under the pictures: the assumptions behind the estimates,
     the regiments and campaigns, the purchases and the dialects. */
  function details(view, data) {
    if (view === 'people') {
      return list([data.people.note, data.ages.note, data.classes.note, ...(data.classes.assumptions || [])]);
    }
    if (view === 'grain') {
      const grain = data.grain;
      const regiments = (grain.regiments || []).map(row => t('{name}: {men} at {station}', {
        name: row.name, men: row.total.toLocaleString(language()), station: row.station || '—' }));
      const campaigns = (grain.campaigns || []).map(row => t('{campaign}: {placed} forces placed, {lost} lost in battle', {
        campaign: row.name || '—', placed: row.placed, lost: row.lost.toLocaleString(language()) }));
      return list([grain.note, ...regiments, ...campaigns]);
    }
    if (view === 'trade') {
      const rows = (data.trade.rows || []).slice(0, 12).map(row => {
        const label = row.label;
        if (row.exports && row.imports) return t('{good}: sold to {to}, bought from {from}', { good: label, to: row.to.join(', ') || '—', from: row.from.join(', ') || '—' });
        if (row.exports) return t('{good}: sold to {to}', { good: label, to: row.to.join(', ') || '—' });
        return t('{good}: bought from {from}', { good: label, from: row.from.join(', ') || '—' });
      });
      return list([data.trade.note, ...rows]);
    }
    const speech = data.speech || {};
    if (speech.empty) return list([speech.empty]);
    const changes = (speech.changes || []).map(row => `${row.rule} — ${row.text}`);
    const dialects = (speech.dialects || []).map(row => t('{name}: {count} towns', { name: row.name, count: row.towns.length }));
    return list([speech.note, ...dialects, ...changes]);
  }

  function render(view) {
    const realm = current;
    const data = sayAll(realm.data);
    const [label, parts] = VIEWS[view];
    const pictures = parts.map(part => `<figure class="realm-dashboard-figure"><img alt="${escape(t('{chart} of {realm}', { chart: t(label), realm: realm.name }))}" src="${escape(fileUrl(realm, 'svg', part))}"></figure>`).join('');
    return pictures + details(view, data);
  }

  async function show(view) {
    if (!current) return;
    current.view = view in VIEWS ? view : 'people';
    for (const tab of host.querySelectorAll('[data-realm-dashboard-view]')) {
      tab.setAttribute('aria-selected', String(tab.dataset.realmDashboardView === current.view));
    }
    const body = host.querySelector('#realm-dashboard-body');
    const realm = current;
    if (!realm.data) {
      body.innerHTML = `<p class="cell-loading">${escape(t('Reading the realm…'))}</p>`;
      const mine = ++version;
      try {
        const response = await realm.fetch(`${base(realm)}?realm=${encodeURIComponent(realm.key)}`);
        const data = await response.json();
        if (mine !== version) return;
        if (!response.ok) throw new Error(sayAll(data).error || t('The realm dashboard could not be made.'));
        realm.data = data;
      } catch (error) {
        if (mine !== version) return;
        body.innerHTML = `<p class="cell-error">${escape(error.message)}</p>`;
        return;
      }
    }
    body.innerHTML = render(realm.view);
    status('');
  }

  async function download(format) {
    const realm = current;
    status(t('Preparing the download…'));
    try {
      const response = await realm.fetch(fileUrl(realm, format));
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(sayAll(body).error || t('The download could not be made'));
      }
      const Helpers = globalThis.AtlasHelpers;
      Helpers.saveBlob(await response.blob(), `${Helpers.safeFilename(`${realm.name} — ${t('Realm dashboard')}`)}.${format}`,
        { document: host.ownerDocument });
      status(t('Downloaded.'));
    } catch (error) {
      status(error.message);
    }
  }

  /* Opens the dialog on a realm: { document, fetch, worldId, realm (the
     realm key, C3), name?, view? }. */
  function open(options = {}) {
    const doc = options.document || globalThis.document;
    if (!doc || !options.worldId || !options.realm) return null;
    build(doc);
    current = {
      worldId: options.worldId, key: String(options.realm), name: options.name || String(options.realm),
      fetch: options.fetch || ((...args) => globalThis.fetch(...args)), view: 'people', data: null,
    };
    host.querySelector('#realm-dashboard-title').textContent = current.name;
    if (!host.open) host.showModal?.();
    version++;
    show(options.view || 'people');
    return host;
  }

  function close() {
    version++;
    if (host?.open) host.close();
  }

  return { open, close, fileUrl };
}));
