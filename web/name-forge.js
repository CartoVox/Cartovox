/* The name forge (world/name_forge.py): batches of names in the world's own
   tongues, for people, families and houses, towns, rivers, inns and ships,
   each with how it is said and what it means. Opened from World › Tools ›
   Name forge. A name can be kept (locked) while the rest are drawn again,
   copied, downloaded as CSV, or made a character page. Nothing else is
   saved. The dialog is built here on first use. */
(function attachAtlasNameForge(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasNameForge = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function nameForgeModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t(key, values)
    ?? key.replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
  // Kinds a person can be made from: a given name, or a house's founder.
  const CHARACTER_KINDS = new Set(['person']);
  // A given name's forms (world/given_forms.py), and the pronouns a page
  // made from a name in one opens with.
  const GENDER_CHOICES = Object.freeze([['', 'Any'], ['feminine', 'Feminine'], ['masculine', 'Masculine'],
    ['neutral', 'Neutral']]);
  const PRONOUNS = Object.freeze({ feminine: 'she/her', masculine: 'he/him', neutral: 'they/them' });

  // The app's state is a script-level binding in app.js, not a property of
  // the window; a test page may set it on globalThis instead.
  const activeWorldId = () => (typeof state !== 'undefined' ? state : globalThis.state)?.activeWorldId || '';

  let host = null;
  let view = null;
  let version = 0;

  /* The forge's query for a batch: the chosen tongue, kind, filters, the
     batch number, and the names already kept so none comes twice. */
  function queryFor(choice, extra = {}) {
    const params = new URLSearchParams();
    const values = { kind: choice.kind || 'person', count: choice.count || 20, batch: choice.batch || 0, ...extra };
    if (choice.language) values.language = choice.language;
    if (choice.tongue) values.tongue = choice.tongue;
    for (const key of ['starts', 'contains', 'meaning']) if (choice[key]) values[key] = choice[key];
    // A given name's form (world/given_forms.py); any form when unset.
    if (choice.gender && (choice.kind || 'person') === 'person') values.gender = choice.gender;
    if (Number(choice.maxLetters) > 0) values.max_letters = Number(choice.maxLetters);
    Object.entries(values).forEach(([key, value]) => params.append(key, String(value)));
    (choice.exclude || []).forEach(name => params.append('exclude', name));
    return params.toString();
  }

  function forgeUrl(worldId, choice, extra) {
    return `/api/worlds/${encodeURIComponent(worldId)}/name-forge?${queryFor(choice, extra)}`;
  }

  function fileUrl(worldId, choice) {
    return `/api/worlds/${encodeURIComponent(worldId)}/name-forge/file?${queryFor(choice)}`;
  }

  /* A batch with the kept names first: they stay where they were, and the
     new batch fills the rest. */
  function merge(kept, fresh, count) {
    const seen = new Set(kept.map(row => row.name.toLowerCase()));
    const rows = [...kept];
    for (const row of fresh) {
      if (rows.length >= count) break;
      if (seen.has(row.name.toLowerCase())) continue;
      seen.add(row.name.toLowerCase());
      rows.push(row);
    }
    return rows;
  }

  /* The batch as plain lines to paste: name, how it is said, its meaning. */
  function plainText(rows) {
    return rows.map(row => [row.name, row.native && row.native !== row.name ? `(${row.native})` : '',
      row.say ? `· ${row.say}` : '', row.meaning ? `— ${row.meaning}` : ''].filter(Boolean).join(' ')).join('\n');
  }

  function node(id) {
    return host?.querySelector(`#${id}`);
  }

  function status(text) {
    const el = node('name-forge-status');
    if (el) el.textContent = text;
  }

  function build(doc) {
    if (host?.isConnected) return host;
    host = doc.createElement('dialog');
    host.id = 'name-forge';
    host.className = 'society-dialog name-forge';
    host.setAttribute('aria-labelledby', 'name-forge-title');
    host.innerHTML = `<div class="modal-head"><div><span class="eyebrow" data-i18n="Peoples">${escape(t('Peoples'))}</span>
      <h2 id="name-forge-title" data-i18n="Name forge">${escape(t('Name forge'))}</h2></div>
      <button type="button" class="close-modal" data-panel-close aria-label="${escape(t('Close name forge'))}" data-i18n-attrs="aria-label">&times;</button></div>
      <div class="modal-body society-body">
        <p class="side-note" data-i18n="Names from this world’s own tongues, each with how it is said and what it means. The same choices always give the same names; names the world already holds are passed over.">${escape(t('Names from this world’s own tongues, each with how it is said and what it means. The same choices always give the same names; names the world already holds are passed over.'))}</p>
        <div class="society-controls">
          <label><span data-i18n="Tongue">${escape(t('Tongue'))}</span><select data-field-tip="Set {field} for the next batch of names." id="name-forge-tongue"></select></label>
          <label><span data-i18n="Kind">${escape(t('Kind'))}</span><select data-field-tip="Set {field} for the next batch of names." id="name-forge-kind"></select></label>
          <label id="name-forge-gender-field"><span data-i18n="Form">${escape(t('Form'))}</span><select data-field-tip="Set {field} for the next batch of names." id="name-forge-gender">
            ${GENDER_CHOICES.map(([value, label]) => `<option value="${value}" data-i18n="${label}">${escape(t(label))}</option>`).join('')}</select></label>
          <label><span data-i18n="Starts with">${escape(t('Starts with'))}</span><input id="name-forge-starts" maxlength="12" autocomplete="off"></label>
          <label><span data-i18n="Contains">${escape(t('Contains'))}</span><input id="name-forge-contains" maxlength="12" autocomplete="off"></label>
          <label><span data-i18n="Meaning holds">${escape(t('Meaning holds'))}</span><input id="name-forge-meaning" maxlength="40" autocomplete="off"></label>
          <label><span data-i18n="Longest">${escape(t('Longest'))}</span><select data-field-tip="Set {field} for the next batch of names." id="name-forge-length">
            <option value="0" data-i18n="Any length">${escape(t('Any length'))}</option>
            ${[5, 7, 9, 12].map(n => `<option value="${n}">${escape(t('{count} letters', { count: n }))}</option>`).join('')}</select></label>
        </div>
        <label class="name-forge-cast" title="${escape(t('Inn cards, town notables, starter characters and quick NPCs get a feminine, masculine or neutral given name, where their tongue tells them apart. Off, they keep the names they have.'))}" data-i18n-attrs="title"><input type="checkbox" id="name-forge-cast">
          <span data-i18n="Give the people this world makes a feminine, masculine or neutral name">${escape(t('Give the people this world makes a feminine, masculine or neutral name'))}</span></label>
        <div class="society-actions">
          <button type="button" class="btn btn-primary btn-sm" data-tip="Generate names using the selected language and filters." id="name-forge-go" data-i18n="Forge names">${escape(t('Forge names'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-tip="Generate another batch while keeping the names you locked." id="name-forge-again" data-i18n="New batch, keep locked">${escape(t('New batch, keep locked'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-tip="Copy the generated names to the clipboard as text." id="name-forge-copy" data-i18n="Copy">${escape(t('Copy'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-tip="Save the batch of names as a CSV table." id="name-forge-csv" data-i18n="Download CSV">${escape(t('Download CSV'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" id="name-forge-table" title="${escape(t('Make a roll table of these names, one result each, for the campaign'))}" data-i18n="Send to a roll table">${escape(t('Send to a roll table'))}</button>
        </div>
        <ol class="name-forge-list" id="name-forge-list"></ol>
      </div>
      <div class="modal-foot"><p id="name-forge-status" role="status" aria-live="polite"></p></div>`;
    (doc.getElementById('app') || doc.body).append(host);
    host.querySelector('[data-panel-close]').addEventListener('click', () => host.close());
    node('name-forge-go').addEventListener('click', () => run({ fresh: true }));
    node('name-forge-again').addEventListener('click', () => run({ fresh: false }));
    node('name-forge-copy').addEventListener('click', copy);
    node('name-forge-csv').addEventListener('click', download);
    node('name-forge-table').addEventListener('click', event => sendToTable(event.currentTarget));
    node('name-forge-list').addEventListener('click', event => {
      const lock = event.target.closest?.('[data-forge-lock]');
      if (lock) { toggleLock(Number(lock.dataset.forgeLock)); return; }
      const page = event.target.closest?.('[data-forge-page]');
      if (page) makePage(Number(page.dataset.forgePage), page);
    });
    node('name-forge-kind').addEventListener('change', showGender);
    node('name-forge-tongue').addEventListener('change', showGender);
    node('name-forge-cast').addEventListener('change', event => setCast(event.target));
    return host;
  }

  /* The Form choice is for a given name in a tongue that tells the forms
     apart; elsewhere it is any form. */
  function showGender() {
    const field = node('name-forge-gender-field');
    if (!field) return;
    const tongue = (view?.catalog?.tongues || []).find(row => row.id === node('name-forge-tongue')?.value);
    const shown = (node('name-forge-kind')?.value || 'person') === 'person' && tongue?.marks_gender !== false;
    field.classList.toggle('hidden', !shown);
    if (!shown && node('name-forge-gender')) node('name-forge-gender').value = '';
  }

  /* The world switch: whether the people the world makes are given a form. */
  async function setCast(box) {
    if (!view) return;
    box.disabled = true;
    try {
      const response = await view.fetch(`/api/worlds/${encodeURIComponent(view.worldId)}/given-names`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ on: Boolean(box.checked) }),
      });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(body.error || t('The setting could not be saved.'));
      status(body.on ? t('The people this world makes now have a feminine, masculine or neutral name.')
        : t('The people this world makes keep the names they had.'));
    } catch (error) {
      box.checked = !box.checked;
      status(error.message);
    } finally {
      box.disabled = false;
    }
  }

  function choice() {
    return {
      language: host?.ownerDocument?.documentElement?.lang || 'en',
      tongue: node('name-forge-tongue')?.value || '',
      kind: node('name-forge-kind')?.value || 'person',
      starts: node('name-forge-starts')?.value.trim() || '',
      contains: node('name-forge-contains')?.value.trim() || '',
      meaning: node('name-forge-meaning')?.value.trim() || '',
      gender: node('name-forge-gender')?.value || '',
      maxLetters: Number(node('name-forge-length')?.value || 0),
      count: 20,
    };
  }

  function fillChoices(catalog) {
    const tongue = node('name-forge-tongue');
    const kind = node('name-forge-kind');
    if (catalog.tongues) view.catalog = catalog;
    const cast = node('name-forge-cast');
    if (cast && 'cast_forms' in catalog) cast.checked = Boolean(catalog.cast_forms);
    if (tongue && !tongue.options.length) {
      tongue.innerHTML = (catalog.tongues || []).map(row => {
        /* Two realms and a count: three and a trailing "…" ran past the
           menu's edge and read as cut off (fresh-eyes walk, Delta V16). */
        const all = row.realms || [];
        const named = all.slice(0, 2).map(realm => realm.name).join(', ');
        const realms = all.length > 2
          ? t('{names} and {count} more', { names: named, count: all.length - 2 }) : named;
        const label = realms ? `${row.label} — ${realms}` : row.label;
        return `<option value="${escape(row.id)}">${escape(label)}</option>`;
      }).join('');
      if (view.tongue) tongue.value = view.tongue;
    }
    if (kind && !kind.options.length) {
      kind.innerHTML = (catalog.kinds || []).map(row =>
        `<option value="${escape(row.id)}">${escape(t(row.label))}</option>`).join('');
      if (view.kind) kind.value = view.kind;
    }
  }

  function render() {
    const list = node('name-forge-list');
    if (!list || !view) return;
    const pages = CHARACTER_KINDS.has(view.result?.kind);
    list.innerHTML = view.rows.map((row, index) => {
      const locked = view.locked.has(row.name);
      const native = row.native && row.native !== row.name ? `<span class="name-forge-native">${escape(row.native)}</span>` : '';
      const house = row.house ? `<span class="name-forge-native">${escape(row.house)}</span>` : '';
      const formLabel = GENDER_CHOICES.find(([value]) => value && value === row.form)?.[1];
      const form = formLabel ? `<span class="name-forge-native">${escape(t(formLabel))}</span>` : '';
      return `<li${locked ? ' class="is-locked"' : ''}>
        <button type="button" class="btn btn-ghost btn-sm" data-forge-lock="${index}" aria-pressed="${locked}"
          title="${escape(t('Keep this name when drawing a new batch'))}">${escape(locked ? t('Kept') : t('Keep'))}<span class="sr-only"> ${escape(row.name)}</span></button>
        <span class="name-forge-name">${escape(row.name)}</span>${native}${house}${form}
        <span class="name-forge-say">${escape(row.say || '')}${row.ipa ? ` <span class="side-note">${escape(row.ipa)}</span>` : ''}</span>
        <span class="name-forge-meaning">${row.meaning ? `“${escape(row.meaning)}”` : ''}</span>
        ${pages ? `<button type="button" class="btn btn-ghost btn-sm" data-forge-page="${index}" title="${escape(t('Make a character page with this name in the Compendium'))}">${escape(t('Make a character page'))}<span class="sr-only"> ${escape(row.name)}</span></button>` : ''}
      </li>`;
    }).join('');
  }

  async function run({ fresh }) {
    if (!view) return;
    const token = ++version;
    const chosen = choice();
    view.tongue = chosen.tongue;
    view.kind = chosen.kind;
    const sameShape = view.result && view.result.kind === chosen.kind && view.result.tongue === chosen.tongue
      && (view.result.gender || '') === chosen.gender;
    const kept = fresh || !sameShape ? [] : view.rows.filter(row => view.locked.has(row.name));
    if (fresh || !sameShape) view.locked = new Set();
    view.batch = fresh ? 0 : view.batch + 1;
    status(t('Forging names…'));
    try {
      const response = await view.fetch(forgeUrl(view.worldId, { ...chosen, batch: view.batch,
        exclude: kept.map(row => row.name) }));
      const body = await response.json().catch(() => ({}));
      if (token !== version) return;
      if (!response.ok) throw new Error(body.error || t('The names could not be made'));
      fillChoices(body.catalog || {});
      if (!chosen.tongue && body.tongue && node('name-forge-tongue')) node('name-forge-tongue').value = body.tongue;
      showGender();
      view.result = body;
      view.rows = merge(kept, body.names || [], chosen.count);
      render();
      status(body.short ? t('Fewer names than asked for: the filters leave this tongue few words to build from.')
        : t('{count} names in {tongue}.', { count: view.rows.length, tongue: body.tongue_label || '' }));
    } catch (error) {
      if (token === version) status(error.message);
    }
  }

  function toggleLock(index) {
    const row = view?.rows[index];
    if (!row) return;
    if (view.locked.has(row.name)) view.locked.delete(row.name);
    else view.locked.add(row.name);
    render();
    // The list is drawn again; the keyboard stays on the name it kept.
    node('name-forge-list')?.querySelector(`[data-forge-lock="${index}"]`)?.focus();
  }

  async function copy() {
    if (!view?.rows.length) return;
    try {
      await globalThis.navigator?.clipboard?.writeText(plainText(view.rows));
      status(t('Copied.'));
    } catch (_error) {
      status(t('The names could not be copied here; download them as CSV instead.'));
    }
  }

  async function download() {
    if (!view) return;
    status(t('Preparing the download…'));
    try {
      const response = await view.fetch(fileUrl(view.worldId, { ...choice(), batch: view.batch }));
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.error || t('The download could not be made'));
      }
      const Helpers = globalThis.AtlasHelpers;
      const stem = `${view.result?.tongue_label || ''} ${t(view.result?.kind_label || 'Names')}`.trim();
      Helpers.saveBlob(await response.blob(), `${Helpers.safeFilename(stem)}.csv`, { document: host.ownerDocument });
      status(t('Downloaded.'));
    } catch (error) {
      status(error.message);
    }
  }

  /* The batch on screen as a roll table (world/roll_tables.py), each name
     one result with its meaning, titled for its tongue and kind. */
  async function sendToTable(button) {
    if (!view?.rows.length) return null;
    const label = view.result?.tongue_label || '';
    const title = `${label} ${t(view.result?.kind_label || 'Names')}`.trim();
    if (button) button.disabled = true;
    status(t('Making the roll table…'));
    try {
      const response = await view.fetch(`/api/worlds/${encodeURIComponent(view.worldId)}/roll-tables`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'from_names', title, tongue: view.result?.tongue || '', tongue_label: label,
          names: view.rows.map(row => ({ name: row.name, meaning: row.meaning || '' })) }),
      });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(body.error || t('The roll table could not be made.'));
      status(t('“{title}” is a roll table of {count} names now, under Campaign → Roll tables.', { title, count: view.rows.length }));
      return body;
    } catch (error) {
      status(error.message);
      return null;
    } finally {
      if (button) button.disabled = false;
    }
  }

  async function makePage(index, button) {
    const row = view?.rows[index];
    if (!row) return;
    button.disabled = true;
    const realm = (view.result?.realms || [])[0];
    const fields = { tongue: view.result?.tongue_label || '', ...(realm ? { realm: realm.name } : {}),
      ...(PRONOUNS[row.form] ? { pronouns: PRONOUNS[row.form] } : {}) };
    try {
      const response = await view.fetch(`/api/worlds/${encodeURIComponent(view.worldId)}/manuscript`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ action: 'create_character', name: row.name, fields, summary: row.meaning ? t('Their name means “{meaning}”.', { meaning: row.meaning }) : '' }),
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

  /* Opens the forge: { document, fetch, worldId, tongue?, realm?, kind? }. */
  function open(options = {}) {
    const doc = options.document || globalThis.document;
    const worldId = options.worldId || activeWorldId();
    if (!doc || !worldId) return null;
    build(doc);
    if (!view || view.worldId !== worldId) {
      node('name-forge-tongue').innerHTML = '';
      node('name-forge-kind').innerHTML = '';
    }
    view = { worldId, fetch: options.fetch || ((...args) => globalThis.fetch(...args)),
      tongue: options.tongue || '', kind: options.kind || 'person', batch: 0, rows: [], locked: new Set(), result: null };
    if (options.kind && node('name-forge-kind')?.options.length) node('name-forge-kind').value = options.kind;
    if (!host.open) host.showModal?.();
    run({ fresh: true });
    return host;
  }

  function install(doc = globalThis.document) {
    const button = doc?.getElementById?.('btn-name-forge');
    if (!button || button.dataset.nameForgeBound) return;
    button.dataset.nameForgeBound = '1';
    button.addEventListener('click', () => open({ document: doc }));
  }

  if (globalThis.document) {
    if (globalThis.document.readyState === 'loading') {
      globalThis.document.addEventListener('DOMContentLoaded', () => install(globalThis.document), { once: true });
    } else install(globalThis.document);
  }

  return { open, install, forgeUrl, fileUrl, queryFor, merge, plainText, sendToTable };
}));
