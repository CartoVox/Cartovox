/* A settlement's services and townsfolk (world/town_services.py), opened
   from a place's action row: what the town has (inns, smiths, temples,
   guilds, its watch and market) with the rule each count came from, its
   inns and smithies named in its tongue, its notable people, and a roll of
   six more townsfolk. Any person can be made a character page; the sheet
   downloads as Markdown. Each inn opens its own card (world/town_services.py
   inn_card): its bill of fare and rooms in the realm's coins, its innkeeper
   and regulars, a house rule and the talk at the bar; it downloads as
   Markdown too. The sheet can be kept on its settlement. */
(function attachAtlasTownServices(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasTownServices = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function townServicesModule() {
  'use strict';
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps the device's own, as toLocaleString() wrote it.
  const deviceNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString(undefined, given)))(value, options, null);
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const sayAll = value => globalThis.AtlasInterfaceLanguage?.sayAll?.(value) ?? value;
  // The form a person's given name is in, once the world gives its people one.
  const FORM_WORDS = Object.freeze({ feminine: 'Feminine', masculine: 'Masculine', neutral: 'Neutral' });
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));

  // The app's state is a script-level binding in app.js, not a property of
  // the window; a test page may set it on globalThis instead.
  const activeWorldId = () => (typeof state !== 'undefined' ? state : globalThis.state)?.activeWorldId || '';

  let host = null;
  let view = null;
  let version = 0;

  function sheetUrl(worldId, place, roll = null, file = false) {
    const query = new URLSearchParams({ place: String(place) });
    if (roll != null) query.set('roll', String(roll));
    return `/api/worlds/${encodeURIComponent(worldId)}/town-services${file ? '/file' : ''}?${query}`;
  }

  function innUrl(worldId, place, inn = 0, file = false) {
    const query = new URLSearchParams({ place: String(place), inn: String(inn) });
    return `/api/worlds/${encodeURIComponent(worldId)}/town-services/inn${file ? '/file' : ''}?${query}`;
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
        <button type="button" class="btn btn-ghost btn-sm" id="town-services-back" hidden data-i18n="Back to the town">${escape(t('Back to the town'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" id="town-services-roll" data-i18n="Roll townsfolk">${escape(t('Roll townsfolk'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" id="town-services-save">${escape(t('Save to settlement'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" id="town-services-edit">${escape(t('Edit all fields'))}</button>
        <button type="button" class="btn btn-ghost btn-sm" id="town-services-file" data-i18n="Download as Markdown">${escape(t('Download as Markdown'))}</button>
        <p id="town-services-status" role="status" aria-live="polite"></p></div>`;
    (doc.getElementById('app') || doc.body).append(host);
    host.querySelector('[data-panel-close]').addEventListener('click', () => host.close());
    node('town-services-roll').addEventListener('click', () => load(view ? view.roll + 1 : 0));
    node('town-services-save').addEventListener('click', async () => {
      const opened = view;
      if (!opened?.sheet) return;
      const button = node('town-services-save');
      const token = version;
      button.disabled = true;
      try {
        const roster = globalThis.AtlasDossierEditor.rosterOf(opened.sheet);
        await globalThis.AtlasHelpers.updateLoreOverrides({fetch: opened.fetch, label: opened.sheet.name},
          opened.worldId, overrides => {
            overrides.settlements ??= {};
            (overrides.settlements[opened.place.id] ??= {}).town_roster = roster;
          });
        doc.dispatchEvent(new CustomEvent('cartovox:dossier-saved', {detail: {
          worldId: opened.worldId, id: 'cities:' + opened.place.id,
        }}));
        if (token === version) {opened.sheet.saved = true; status(t('Saved.'));}
      } catch (error) {
        if (token === version) {status(error.message); button.disabled = false;}
      }
    });
    node('town-services-edit').addEventListener('click', () => {
      const opened = view;
      if (opened?.sheet) globalThis.AtlasDossierEditor.open({worldId: opened.worldId,
        id: 'cities:' + opened.place.id, section: 'roster', sheet: opened.sheet,
        onSave: () => {if (opened === view) return load();}});
    });
    node('town-services-file').addEventListener('click', download);
    node('town-services-back').addEventListener('click', () => showInn(null));
    node('town-services-body').addEventListener('click', event => {
      const page = event.target.closest?.('[data-town-person]');
      if (page) makePage(page.dataset.townPerson, page);
      const inn = event.target.closest?.('[data-town-inn]');
      if (inn) loadInn(Number(inn.dataset.townInn));
    });
    return host;
  }

  function personRow(person, key) {
    // Every row's button reads the same; each is described by its person's name.
    return `<li><span class="society-person" id="town-person-${escape(key)}">${escape(person.name)}</span>
      <span>${escape(person.role)}</span>
      <span class="side-note">${escape(person.faith)} · ${escape(person.trait)}${FORM_WORDS[person.form] ? ` · ${escape(t(FORM_WORDS[person.form]))}` : ''}</span>
      ${person.meaning ? `<span class="side-note">${escape(t('“{meaning}”', { meaning: person.meaning }))}</span>` : ''}
      <button type="button" class="btn btn-ghost btn-sm" data-town-person="${escape(key)}" aria-describedby="town-person-${escape(key)}" title="${escape(t('Make a character page for this person in the Compendium'))}">${escape(t('Make a character page'))}</button></li>`;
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
    const people = t('about {count} people', { count: deviceNumber(Number(sheet.people)) });
    const realm = sheet.realm ? ` · ${escape(sheet.realm.name)}` : '';
    const faith = sheet.faith?.written ? '' : `<p class="side-note">${escape(t('The realm’s faith is not written yet; name it in the lore editor and the temples take its name.'))}</p>`;
    body.innerHTML = `<p><strong>${escape(sayAll(sheet.size))}</strong>, ${escape(people)}${realm}${sheet.tongue_label ? ` · ${escape(sheet.tongue_label)}` : ''}</p>
      <p class="side-note">${escape(sayAll(sheet.caveat))}</p>
      <h3 data-i18n="What the town has">${escape(t('What the town has'))}</h3>
      <div class="society-table"><table><tbody>${sheet.services.map(line).join('')}</tbody></table></div>
      ${faith}
      ${sheet.inns?.length ? `<h3 data-i18n="Inns and taverns">${escape(t('Inns and taverns'))}</h3>
        <ul class="society-people">${sheet.inns.map((inn, index) => `<li><span class="society-person" id="town-inn-${index}">${escape(inn.name)}</span>
          <span class="side-note">${escape(inn.native)} · “${escape(inn.meaning)}”</span>
          <button type="button" class="btn btn-ghost btn-sm" data-town-inn="${index}" aria-describedby="town-inn-${index}" title="${escape(t('Its bill of fare, rooms, prices, people and rumours'))}">${escape(t('Open the inn’s card'))}</button></li>`).join('')}</ul>` : ''}
      ${sheet.smithies?.length ? `<h3 data-i18n="Smithies">${escape(t('Smithies'))}</h3><p>${escape(sheet.smithies.join(' · '))}</p>` : ''}
      <h3 data-i18n="Notable people">${escape(t('Notable people'))}</h3>
      <ul class="society-people">${(sheet.notables || []).map((person, index) => personRow(person, `n${index}`)).join('')}</ul>
      <h3 data-i18n="Townsfolk">${escape(t('Townsfolk'))}</h3>
      <ul class="society-people">${(sheet.townsfolk || []).map((person, index) => personRow(person, `t${index}`)).join('')}</ul>`;
  }

  /* One inn's card, in the sheet's place; Back to the town returns. */
  function renderInn() {
    const body = node('town-services-body');
    const card = view?.inn && sayAll(view.inn);
    if (!body || !card) return;
    const priced = row => `<tr><td>${escape(sayAll(row.what))}</td><td class="society-num">${escape(row.price)}</td></tr>`;
    const people = [card.innkeeper ? personRow(card.innkeeper, 'i0') : '',
      ...(card.regulars || []).map((person, index) => personRow(person, `r${index}`))].join('');
    /* The sign's own words and the beds are the card's content, not notes
       to fold behind an "i": folded, the head read "name (i) ·" and the beds
       were gone (fresh-eyes walk, Delta V16). */
    body.innerHTML = `<p><strong>${escape(card.name)}</strong> · <span class="side-note" data-keep-note>${escape(card.native)} · “${escape(card.meaning)}”</span></p>
      <p class="side-note" data-keep-note>${escape(t('{count} beds to let', { count: card.rooms_to_let }))}${card.realm ? ` · ${escape(t('prices in the coins of {realm}', { realm: card.realm }))}` : ''}</p>
      <h3 data-i18n="Bill of fare">${escape(t('Bill of fare'))}</h3>
      <div class="society-table"><table><tbody>${[...card.fare, ...card.drinks].map(priced).join('')}</tbody></table></div>
      <h3 data-i18n="Rooms">${escape(t('Rooms'))}</h3>
      <div class="society-table"><table><tbody>${card.rooms.map(priced).join('')}</tbody></table></div>
      <h3 data-i18n="Who is here">${escape(t('Who is here'))}</h3>
      <ul class="society-people">${people}</ul>
      <h3 data-i18n="House rule">${escape(t('House rule'))}</h3><p>${escape(card.house_rule)}</p>
      ${card.rumours?.length ? `<h3 data-i18n="Talk at the bar">${escape(t('Talk at the bar'))}</h3>
        <ul>${card.rumours.map(text => `<li>${escape(text)}</li>`).join('')}</ul>` : ''}
      <p class="side-note">${escape(card.caveat)}</p>`;
  }

  function showInn(card) {
    if (!view) return;
    const left = view.inn;
    view.inn = card;
    node('town-services-back').hidden = view.direct || !card;
    node('town-services-roll').hidden = Boolean(card);
    node('town-services-save').hidden = Boolean(card);
    if (card) {
      renderInn();
      // The city window has no Compendium editor. Keep the same card and
      // prices, with only the actions the window can handle.
      if (view.direct) host.querySelectorAll('[data-town-person]').forEach(button => button.remove());
    }
    else render();
    // Back to the town returns to the inn's own button on the sheet.
    const opener = !card && left ? host.querySelector(`[data-town-inn="${Number(left.inn)}"]`) : null;
    (opener || node('town-services-body'))?.focus?.();
  }

  async function loadInn(index) {
    if (!view) return;
    const token = ++version;
    status(t('Reading the inn…'));
    try {
      const response = await view.fetch(innUrl(view.worldId, view.place.id, index));
      const body = await response.json().catch(() => ({}));
      if (token !== version) return;
      if (!response.ok) throw new Error(body.error || t('The inn could not be read'));
      showInn(body);
      status('');
    } catch (error) {
      if (token === version) status(error.message);
    }
  }

  async function load(roll = null) {
    if (!view) return;
    const token = ++version;
    node('town-services-save').disabled = true;
    node('town-services-edit').disabled = true;
    status(t('Reading the town…'));
    try {
      const response = await view.fetch(sheetUrl(view.worldId, view.place.id, roll));
      const body = await response.json().catch(() => ({}));
      if (token !== version) return;
      if (!response.ok) throw new Error(body.error || t('The town could not be read'));
      view.sheet = body;
      view.roll = body.roll;
      node('town-services-save').disabled = Boolean(body.saved);
      node('town-services-edit').disabled = false;
      render();
      status('');
    } catch (error) {
      if (token === version) status(error.message);
    }
  }

  function personFor(key) {
    if (key === 'i0') return view?.inn?.innkeeper || null;
    const list = key.startsWith('r') ? view?.inn?.regulars
      : key.startsWith('n') ? view?.sheet?.notables : view?.sheet?.townsfolk;
    return list?.[Number(key.slice(1))] || null;
  }

  async function makePage(key, button) {
    const person = personFor(key);
    if (!person) return;
    button.disabled = true;
    const sheet = view.sheet;
    // A person given a form (world/given_forms.py) has the pronouns it says.
    const pronouns = ({ feminine: 'she/her', masculine: 'he/him', neutral: 'they/them' })[person.form];
    const fields = { home: sheet.name, role: person.role, house: person.house, ...(pronouns ? { pronouns } : {}),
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
    const inn = view.inn;
    try {
      const response = await view.fetch(inn ? innUrl(view.worldId, view.place.id, inn.inn, true)
        : sheetUrl(view.worldId, view.place.id, view.roll, true));
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.error || t('The download could not be made'));
      }
      const Helpers = globalThis.AtlasHelpers;
      Helpers.saveBlob(await response.blob(), `${Helpers.safeFilename(inn ? `${view.sheet.name} — ${inn.name}`
        : `${view.sheet.name} — ${t('Services and townsfolk')}`)}.md`, { document: host.ownerDocument });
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
    view = { worldId, place, roll: 0, sheet: null, inn: null, fetch: options.fetch || ((...args) => globalThis.fetch(...args)) };
    node('town-services-title').textContent = place.name || place.id;
    node('town-services-body').innerHTML = '';
    node('town-services-back').hidden = true;
    view.direct = Number.isInteger(options.inn);
    for (const action of ['roll', 'save', 'edit', 'file']) node('town-services-' + action).hidden = view.direct;
    if (!host.open) host.showModal?.();
    if (view.direct) loadInn(options.inn);
    else load();
    return host;
  }

  return { open, sheetUrl, innUrl };
}));
