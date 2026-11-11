/* A settlement's services and townsfolk (world/town_services.py), opened
   from a place's action row: what the town has (inns, smiths, temples,
   guilds, its watch and market) with the rule each count came from, its
   inns and smithies named in its tongue, its notable people, and a roll of
   six more townsfolk. Any person can be made a character page; the sheet
   downloads as Markdown. Nothing else is saved. */
(function attachAtlasTownServices(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasTownServices = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function townServicesModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const sayAll = value => globalThis.AtlasInterfaceLanguage?.sayAll?.(value) ?? value;
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));

  // The app's state is a script-level binding in app.js, not a property of
  // the window; a test page may set it on globalThis instead.
  const activeWorldId = () => (typeof state !== 'undefined' ? state : globalThis.state)?.activeWorldId || '';

  let host = null;
  let view = null;
  let version = 0;

  function sheetUrl(worldId, place, roll = 0, file = false) {
    const query = new URLSearchParams({ place: String(place), roll: String(roll) });
    return `/api/worlds/${encodeURIComponent(worldId)}/town-services${file ? '/file' : ''}?${query}`;
  }

  function node(id) {
    return host?.querySelector(`#${id}`);
  }

  function status(text) {
    const el = node('town-services-status');
    if (el) el.textContent = text;
  }

  function build(doc) {
    if (host?.isConnected) return host;
    host = doc.createElement('dialog');
    host.id = 'town-services';
    host.className = 'society-dialog town-services';
    host.setAttribute('aria-labelledby', 'town-services-title');
    host.innerHTML = `<div class="modal-head"><div><span class="eyebrow" data-i18n="Services and townsfolk">${escape(t('Services and townsfolk'))}</span>
      <h2 id="town-services-title"></h2></div>
      <button type="button" class="close-modal" data-panel-close aria-label="${escape(t('Close services and townsfolk'))}" data-i18n-attrs="aria-label">&times;</button></div>
      <div class="modal-body society-body" id="town-services-body" tabindex="-1"></div>
      <div class="modal-foot society-actions">
        <button type="button" class="btn btn-ghost btn-sm" id="town-services-roll" data-i18n="Roll townsfolk">${escape(t('Roll townsfolk'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" id="town-services-file" data-i18n="Download as Markdown">${escape(t('Download as Markdown'))}</button>
        <p id="town-services-status" role="status" aria-live="polite"></p></div>`;
    (doc.getElementById('app') || doc.body).append(host);
    host.querySelector('[data-panel-close]').addEventListener('click', () => host.close());
    node('town-services-roll').addEventListener('click', () => load(view ? view.roll + 1 : 0));
    node('town-services-file').addEventListener('click', download);
    node('town-services-body').addEventListener('click', event => {
      const page = event.target.closest?.('[data-town-person]');
      if (page) makePage(page.dataset.townPerson, page);
    });
    return host;
  }

  function personRow(person, key) {
    return `<li><span class="society-person">${escape(person.name)}</span>
      <span>${escape(person.role)}</span>
      <span class="side-note">${escape(person.faith)} · ${escape(person.trait)}</span>
      ${person.meaning ? `<span class="side-note">${escape(t('“{meaning}”', { meaning: person.meaning }))}</span>` : ''}
      <button type="button" class="btn btn-ghost btn-sm" data-town-person="${escape(key)}" title="${escape(t('Make a character page for this person in the Compendium'))}">${escape(t('Make a character page'))}</button></li>`;
  }

  function render() {
    const body = node('town-services-body');
    // The server sends each line with its message (world/ui_text.py): said
    // here in the reader's language, English as it came.
    const sheet = view?.sheet && sayAll(view.sheet);
    if (!body || !sheet) return;
    const line = row => `<tr><td class="society-num">${row.count > 1 ? escape(row.count) : ''}</td>
      <td>${escape(sayAll(row.what))}${row.names?.length ? `<br><span class="side-note">${escape(row.names.join(', '))}</span>` : ''}</td>
      <td class="side-note">${escape(sayAll(row.why))}</td></tr>`;
    const people = t('about {count} people', { count: Number(sheet.people).toLocaleString() });
    const realm = sheet.realm ? ` · ${escape(sheet.realm.name)}` : '';
    const faith = sheet.faith?.written ? '' : `<p class="side-note">${escape(t('The realm’s faith is not written yet; name it in the lore editor and the temples take its name.'))}</p>`;
    body.innerHTML = `<p><strong>${escape(sayAll(sheet.size))}</strong>, ${escape(people)}${realm}${sheet.tongue_label ? ` · ${escape(sheet.tongue_label)}` : ''}</p>
      <p class="side-note">${escape(sayAll(sheet.caveat))}</p>
      <h3 data-i18n="What the town has">${escape(t('What the town has'))}</h3>
      <div class="society-table"><table><tbody>${sheet.services.map(line).join('')}</tbody></table></div>
      ${faith}
      ${sheet.inns?.length ? `<h3 data-i18n="Inns and taverns">${escape(t('Inns and taverns'))}</h3>
        <ul class="society-people">${sheet.inns.map(inn => `<li><span class="society-person">${escape(inn.name)}</span>
          <span class="side-note">${escape(inn.native)} · “${escape(inn.meaning)}”</span></li>`).join('')}</ul>` : ''}
      ${sheet.smithies?.length ? `<h3 data-i18n="Smithies">${escape(t('Smithies'))}</h3><p>${escape(sheet.smithies.join(' · '))}</p>` : ''}
      <h3 data-i18n="Notable people">${escape(t('Notable people'))}</h3>
      <ul class="society-people">${(sheet.notables || []).map((person, index) => personRow(person, `n${index}`)).join('')}</ul>
      <h3 data-i18n="Townsfolk">${escape(t('Townsfolk'))}</h3>
      <ul class="society-people">${(sheet.townsfolk || []).map((person, index) => personRow(person, `t${index}`)).join('')}</ul>`;
  }

  async function load(roll = 0) {
    if (!view) return;
    const token = ++version;
    status(t('Reading the town…'));
    try {
      const response = await view.fetch(sheetUrl(view.worldId, view.place.id, roll));
      const body = await response.json().catch(() => ({}));
      if (token !== version) return;
      if (!response.ok) throw new Error(body.error || t('The town could not be read'));
      view.sheet = body;
      view.roll = roll;
      render();
      status('');
    } catch (error) {
      if (token === version) status(error.message);
    }
  }

  function personFor(key) {
    const list = key.startsWith('n') ? view?.sheet?.notables : view?.sheet?.townsfolk;
    return list?.[Number(key.slice(1))] || null;
  }

  async function makePage(key, button) {
    const person = personFor(key);
    if (!person) return;
    button.disabled = true;
    const sheet = view.sheet;
    const fields = { home: sheet.name, role: person.role, house: person.house,
      ...(sheet.realm ? { realm: sheet.realm.name } : {}), ...(sheet.tongue_label ? { tongue: sheet.tongue_label } : {}) };
    try {
      const response = await view.fetch(`/api/worlds/${encodeURIComponent(view.worldId)}/manuscript`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'create_character', name: person.name, fields,
          summary: `${person.role} of [[${sheet.name}]]; ${person.trait}.` }),
      });
      const body = await response.json().catch(() => ({}));
      if (!response.ok || !body.character) throw new Error(body.error || t('The character page could not be made.'));
      status(t('{name} now has a character page in the Compendium.', { name: body.character.name }));
      button.textContent = t('Page made');
    } catch (error) {
      status(error.message);
      button.disabled = false;
    }
  }

  async function download() {
    if (!view?.sheet) return;
    status(t('Preparing the download…'));
    try {
      const response = await view.fetch(sheetUrl(view.worldId, view.place.id, view.roll, true));
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.error || t('The download could not be made'));
      }
      const Helpers = globalThis.AtlasHelpers;
      Helpers.saveBlob(await response.blob(), `${Helpers.safeFilename(`${view.sheet.name} — ${t('Services and townsfolk')}`)}.md`,
        { document: host.ownerDocument });
      status(t('Downloaded.'));
    } catch (error) {
      status(error.message);
    }
  }

  /* Opens the sheet on a settlement: { document, fetch, worldId, place: { id, name } }. */
  function open(options = {}) {
    const doc = options.document || globalThis.document;
    const worldId = options.worldId || activeWorldId();
    const place = options.place || {};
    if (!doc || !worldId || !place.id) return null;
    build(doc);
    view = { worldId, place, roll: 0, sheet: null, fetch: options.fetch || ((...args) => globalThis.fetch(...args)) };
    node('town-services-title').textContent = place.name || place.id;
    node('town-services-body').innerHTML = '';
    if (!host.open) host.showModal?.();
    load(0);
    return host;
  }

  return { open, sheetUrl };
}));
