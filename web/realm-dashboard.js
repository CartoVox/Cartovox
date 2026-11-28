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
    const scope = realm.scope && (!part || part === 'speech') ? `&scope=${encodeURIComponent(realm.scope)}` : '';
    return `${base(realm)}/file?realm=${encodeURIComponent(realm.key)}&format=${format}&lang=${encodeURIComponent(language())}${part ? `&part=${part}` : ''}${scope}`;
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
      <div class="realm-dashboard-tabs" role="tablist" aria-labelledby="realm-dashboard-title">${Object.entries(VIEWS).map(([key, [label]]) =>
        `<button type="button" role="tab" class="btn btn-ghost btn-sm" id="realm-dashboard-tab-${key}" aria-controls="realm-dashboard-body" data-realm-dashboard-view="${key}" data-i18n="${escape(label)}">${escape(t(label))}</button>`).join('')}</div>
      <div class="modal-body realm-dashboard-body" id="realm-dashboard-body" role="tabpanel" tabindex="0"></div>
      <div class="modal-foot realm-dashboard-foot"><span data-i18n="Download">${escape(t('Download'))}</span><span>${FILES.map(([format, label]) =>
        `<button type="button" class="btn btn-ghost btn-sm" data-realm-dashboard-file="${format}" data-i18n="${escape(label)}">${escape(t(label))}</button>`).join('')}</span>
      <p id="realm-dashboard-status" role="status" aria-live="polite"></p></div>`;
    (doc.getElementById('app') || doc.body).append(host);
    host.querySelector('[data-panel-close]').addEventListener('click', () => host.close());
    host.addEventListener('change', event => {
      if (current && event.target.id === 'realm-dashboard-scope') {
        current.scope = event.target.value;
        draw(current, ++version);
      }
    });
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
    const name = escape(t('{chart} of {realm}', { chart: t(label), realm: realm.name }));
    const pictures = parts.map(part => `<figure class="realm-dashboard-figure" data-realm-dashboard-part="${part}" role="img" aria-label="${name}"><p class="cell-loading">${escape(t('Reading the realm…'))}</p></figure>`).join('');
    const scope = view === 'speech' && data.sheets?.length ? `<label>${escape(t('Map scope'))}
      <select id="realm-dashboard-scope"><option value="">${escape(realm.name)}</option>${data.sheets.map(sheet =>
        `<option value="${escape(sheet.key)}"${realm.scope === sheet.key ? ' selected' : ''}>${escape(sheet.title)}</option>`).join('')}</select></label>` : '';
    return scope + pictures + details(view, data);
  }

  /* The dialog's own surface and inks as #rrggbb, so the server draws the
     charts in the reader's theme instead of on a sheet of white paper. */
  function themeColours() {
    const doc = host.ownerDocument;
    const hex = value => {
      const [r, g, b] = (String(value).match(/[\d.]+/g) || []).map(Number);
      return [r, g, b].every(Number.isFinite)
        ? `#${[r, g, b].map(v => Math.round(v).toString(16).padStart(2, '0')).join('')}` : '';
    };
    const probe = doc.createElement('span');
    host.append(probe);
    probe.style.color = 'var(--ink)';
    const ink = hex(getComputedStyle(probe).color);
    probe.style.color = 'var(--ink-2)';
    const muted = hex(getComputedStyle(probe).color);
    probe.remove();
    const paper = hex(getComputedStyle(host).backgroundColor);
    return paper && ink && muted ? { paper, ink, muted } : null;
  }

  /* A chart placed in the page rather than as a picture, so its text is
     drawn in the app's own type. Its ids are made the part's own, since
     two charts may name the same clip. Only the server's SVG arrives here;
     anything that could run is still left out. */
  function inline(figure, part, text) {
    const prefixed = text.replace(/id="([^"]+)"/g, `id="rd-${part}-$1"`)
      .replace(/url\(#([^)]+)\)/g, `url(#rd-${part}-$1)`)
      .replace(/href="#([^"]+)"/g, `href="#rd-${part}-$1"`);
    const svg = new DOMParser().parseFromString(prefixed, 'image/svg+xml').documentElement;
    if (!svg || svg.nodeName !== 'svg') return false;
    for (const node of svg.querySelectorAll('script, foreignObject')) node.remove();
    for (const node of [svg, ...svg.querySelectorAll('*')]) {
      for (const attribute of [...node.attributes]) {
        if (/^on/i.test(attribute.name)) node.removeAttribute(attribute.name);
      }
    }
    svg.removeAttribute('width');
    svg.removeAttribute('height');
    svg.setAttribute('aria-hidden', 'true');
    figure.replaceChildren(figure.ownerDocument.importNode(svg, true));
    return true;
  }

  async function draw(realm, mine) {
    const colours = themeColours();
    for (const figure of host.querySelectorAll('[data-realm-dashboard-part]')) {
      const part = figure.dataset.realmDashboardPart;
      const look = colours ? `&${new URLSearchParams(colours)}` : '';
      try {
        const response = await realm.fetch(fileUrl(realm, 'svg', part) + look);
        const text = response.ok ? await response.text() : '';
        if (mine !== version || !figure.isConnected) return;
        if (text && inline(figure, part, text)) continue;
      } catch {
        if (mine !== version || !figure.isConnected) return;
      }
      figure.innerHTML = `<img alt="" src="${escape(fileUrl(realm, 'svg', part))}">`;
    }
  }

  async function show(view) {
    if (!current) return;
    current.view = view in VIEWS ? view : 'people';
    for (const tab of host.querySelectorAll('[data-realm-dashboard-view]')) {
      const chosen = tab.dataset.realmDashboardView === current.view;
      tab.setAttribute('aria-selected', String(chosen));
      // Only the chosen tab is a Tab stop; the arrow keys move between them.
      tab.tabIndex = chosen ? 0 : -1;
    }
    const body = host.querySelector('#realm-dashboard-body');
    // The panel is read as the chosen tab's, and scrolls from the keyboard.
    body.setAttribute('aria-labelledby', `realm-dashboard-tab-${current.view}`);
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
    draw(realm, ++version);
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
