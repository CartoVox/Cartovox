/* One editor over the page the author is reading. Keep only the fields that
   changed, so edits made to other parts of the world survive this save. */
(function attach(root) {
  'use strict';
  const t = (key, values) => root.AtlasInterfaceLanguage?.t(key, values) ?? key;
  const say = value => root.AtlasInterfaceLanguage?.sayAll(value) ?? value;
  const esc = value => String(value ?? '').replace(/[&<>"']/g, c =>
    ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const personFields = {name: 'Name', given: 'Given name', house: 'House', say: 'Pronunciation',
    meaning: 'Meaning', role: 'Role', trade: 'Trade', trait: 'Trait', faith: 'Faith', form: 'Form'};
  const ROSTER = {
    services: ['What the town has', {count: 'Count', what: 'Description', why: 'Reason'}],
    inns: ['Inns and taverns', {name: 'Name', native: 'Spelling', meaning: 'Meaning'}],
    smithies: ['Smithies', {name: 'Name'}],
    guilds: ['Guilds', {name: 'Name', trade: 'Trade'}],
    notables: ['Notable people', personFields],
    townsfolk: ['Townsfolk', personFields],
  };

  function rosterOf(sheet) {
    return structuredClone(Object.fromEntries(['roll', ...Object.keys(ROSTER)].map(key => [key, sheet[key]])));
  }

  function writePath(document, path, value) {
    if (path.some(key => ['__proto__', 'prototype', 'constructor'].includes(key))) throw Error(t('Invalid field'));
    let row = document;
    for (const key of path.slice(0, -1)) {
      if (Array.isArray(row)) {
        row = row.find(item => item.id === key);
        if (!row) throw Error(t('This entry changed while you were editing.'));
      } else row = row[key] ??= {};
    }
    if (value === undefined) delete row[path.at(-1)];
    else row[path.at(-1)] = value;
  }

  function fieldHtml(field, index) {
    const attr = ' data-tip="Set the value this entry will show after saving." data-field="' + index + '" aria-label="' + esc(field.label) + '"' + (field.required ? ' required' : '');
    if (field.goods) return '<details data-goods="' + index + '"><summary>' + esc(field.label) + '</summary>'
      + field.choices.map(row => '<label class="dossier-reset"><input type="checkbox" data-tip="Include this good in the saved entry." value="' + esc(row.id) + '"'
        + (field.value.includes(row.id) ? ' checked' : '') + '>' + esc(row.name) + '</label>').join('') + '</details>';
    if (field.choices) {
      const choices = [...field.choices];
      if (!choices.some(row => row.id === field.value)) choices.unshift({id: field.value, name: field.value});
      return '<select' + attr + '>' + choices.map(row =>
        '<option value="' + esc(row.id) + '"' + (row.id === field.value ? ' selected' : '') + '>' + esc(row.name)
        + '</option>').join('') + '</select>';
    }
    if (field.numeric) return '<input type="number"' + attr + (field.whole ? ' min="0" step="1"' : ' step="any"')
      + ' value="' + esc(field.value) + '">';
    let limit = 20000;
    const key = field.path.at(-1);
    if (field.path[0] === 'regiments') limit = key === 'name' ? 120 : 2000;
    if (field.path[0] === 'markets') limit = ['name', 'famous_for'].includes(key) ? 200 : 2000;
    return '<textarea rows="2" maxlength="' + limit + '"' + attr + '>' + esc(field.value) + '</textarea>';
  }

  async function read(url, request = fetch) {
    const response = await request(url);
    const body = await response.json();
    if (!response.ok) throw Error(body.error || t('The page could not be read.'));
    return body;
  }

  function rosterRow(group, value) {
    const row = group === 'smithies' ? {name: value} : say(value);
    return '<div class="dossier-roster-row">' + Object.entries(ROSTER[group][1]).map(([key, label]) =>
      '<label>' + esc(t(label)) + (key === 'count'
        ? '<input type="number" min="0" max="10000000" required data-tip="Set this detail in the settlement roster." data-roster-key="count" value="' + esc(row[key]) + '">'
        : '<textarea rows="2" aria-label="' + esc(t(label)) + '" maxlength="' + (key === 'name' ? 200 : 4000) + '" data-tip="Set this detail in the settlement roster." data-roster-key="' + key + '">' + esc(row[key]) + '</textarea>') + '</label>').join('')
      + '<button type="button" data-remove-row data-tip="Remove this row from the draft.">' + esc(t('Remove')) + '</button></div>';
  }

  function rosterHtml(sheet) {
    return Object.entries(ROSTER).map(([key, [label]]) =>
      '<details data-roster-group="' + key + '"><summary>' + esc(t(label)) + '</summary>'
      + sheet[key].map(row => rosterRow(key, row)).join('')
      + '<button type="button" data-add-row data-tip="Add a row to this group.">' + esc(t('Add')) + '</button></details>').join('');
  }

  function collectRoster(container, sheet) {
    const saved = rosterOf(sheet);
    for (const group of container.querySelectorAll('[data-roster-group]')) {
      const key = group.dataset.rosterGroup;
      saved[key] = Array.from(group.querySelectorAll('.dossier-roster-row'), node => {
        const original = sheet[key][node.dataset.index];
        if (key === 'smithies') return node.querySelector('textarea').value.trim();
        const row = structuredClone(original || {});
        for (const input of node.querySelectorAll('[data-roster-key]')) {
          const field = input.dataset.rosterKey;
          if (original && input.value === input.defaultValue) continue;
          row[field] = field === 'count' ? Number(input.value) : input.value.trim();
          if (row.i18n) delete row.i18n[field];
        }
        return row;
      });
    }
    return saved;
  }

  async function open({worldId, id, ringId = '', dossier, index, section = '', from, sheet, onSave}) {
    if (!worldId || !id || !/^(cities|realms|tongues):/.test(id)) return;
    const dialog = document.createElement('dialog');
    dialog.className = 'society-dialog dossier-editor';
    dialog.setAttribute('aria-labelledby', 'dossier-editor-title');
    dialog.innerHTML = '<form><div class="modal-head"><h2 id="dossier-editor-title"></h2></div>'
      + '<div class="modal-body"></div><div class="modal-foot"><span role="status"></span>'
      + '<button type="button" class="btn btn-ghost" data-close data-tip="Close the editor and discard unsaved changes.">' + esc(t('Cancel')) + '</button>'
      + '<button type="submit" class="btn btn-primary" data-tip="Save the edited fields on this entry." disabled>' + esc(t('Save')) + '</button></div></form>';
    (document.getElementById('app') || document.body).append(dialog);
    const form = dialog.querySelector('form'), body = form.querySelector('.modal-body');
    const status = form.querySelector('[role=status]'), save = form.querySelector('[type=submit]');
    const close = form.querySelector('[data-close]');
    if (from?.label) {
      close.textContent = t('Back to {place}', {place: from.label});
      // Once the draft changes, the two choices are Save and Cancel.
      form.addEventListener('input', () => { close.textContent = t('Cancel'); }, {once: true});
      form.addEventListener('click', event => {
        if (event.target.closest('[data-add-link], [data-remove-row], [data-add-row]')) close.textContent = t('Cancel');
      });
    }
    close.onclick = () => dialog.close();
    dialog.addEventListener('close', () => dialog.remove(), {once: true});
    dialog.showModal();
    const api = '/api/worlds/' + encodeURIComponent(worldId);
    const request = ringId ? (url, options) => fetch(url + (url.includes('?') ? '&' : '?')
      + 'ring=' + encodeURIComponent(ringId), options) : fetch;
    status.textContent = t('Reading the world…');
    try {
      const [page, catalog, baseline] = await Promise.all([
        dossier?.page_fields ? dossier : read(api + '/gazetteer/entry?id=' + encodeURIComponent(id) + '&edit=1', request),
        index || read(api + '/gazetteer', request), read(api + '/lore_overrides', request),
      ]);
      if (!dialog.open) return;
      const fields = say(page).page_fields;
      form.querySelector('h2').textContent = t('Edit {name}', {name: page.name});
      status.textContent = '';
      const groups = new Map();
      fields.forEach((field, n) => {
        if (!groups.has(field.group)) groups.set(field.group, {title: field.heading, rows: []});
        if (field.goods) {groups.get(field.group).rows.push(fieldHtml(field, n)); return;}
        groups.get(field.group).rows.push('<label>' + esc(field.label)
          + fieldHtml(field, n) + '</label>' + (field.reset ? '<label class="dossier-reset"><input type="checkbox" data-tip="Use the generated value again when you save." data-reset="'
          + n + '">' + esc(t('Use generated value')) + '</label>' : ''));
      });
      const links = page.related || [];
      const entries = catalog.entries.filter(row => row.id !== id);
      const linkRow = row => '<div class="dossier-link" data-id="' + esc(row.id) + '"><strong>' + esc(row.name)
        + '</strong><label>' + esc(t('Relationship')) + '<textarea rows="1" data-tip="Describe how these two entries are connected.">' + esc(row.relation)
        + '</textarea></label><button type="button" data-remove-row data-tip="Remove this row from the draft.">' + esc(t('Remove')) + '</button></div>';
      groups.set('connected', {title: t('Connected'), rows: [
        '<div data-links>' + say(links).map(linkRow).join('') + '</div><label>' + esc(t('Page'))
        + '<select data-tip="Choose the entry to connect to this page." data-target>' + entries.map(row => '<option value="' + esc(row.id) + '">' + esc(row.name)
          + ' · ' + esc(say(row).kind_label) + '</option>').join('') + '</select></label>'
        + '<button type="button" data-add-link data-tip="Connect the selected entry to this page.">' + esc(t('Add connection')) + '</button>',
      ]});
      if (page.kind === 'tongues' && page.tongue_figures?.length) {
        groups.set('studio', {title: t('Font, signs and grammar'), rows: [
          '<button type="button" data-tongue-studio="' + esc(id.slice('tongues:'.length)) + '" data-tongue-studio-world="'
          + esc(worldId) + '" data-tongue-studio-label="' + esc(page.name) + '">' + esc(t('Font, signs and grammar')) + '</button>']});
      }
      if (page.kind === 'cities') groups.set('roster', {title: t('Services and townsfolk'), rows: ['<div data-roster></div>']});
      body.innerHTML = [...groups].map(([key, group]) => '<details data-edit-section="' + esc(key)
        + '"' + (key === (groups.has(section) ? section : 'identity') ? ' open' : '') + '><summary>'
        + esc(group.title) + '</summary>' + group.rows.join('') + '</details>').join('');
      save.disabled = false;
      const start = body.querySelector('details[open]');
      const focus = from && start?.querySelector('[data-field]');
      (focus || start?.querySelector('summary'))?.focus();
      const roster = body.querySelector('[data-roster]');
      const place = id.slice(id.indexOf(':') + 1);
      let rosterDirty = false;
      if (roster) {
        const load = async () => {
          try {
            roster.textContent = t('Reading the town…');
            sheet = sheet || await read(api + '/town-services?place=' + encodeURIComponent(place), request);
            if (!dialog.open) return;
            roster.innerHTML = rosterHtml(sheet);
            for (const group of roster.querySelectorAll('[data-roster-group]')) {
              Array.from(group.querySelectorAll('.dossier-roster-row')).forEach((row, i) => {row.dataset.index = i;});
            }
            if (!sheet.saved) roster.insertAdjacentHTML('beforeend', '<label class="dossier-reset"><input type="checkbox" data-tip="Keep this roster with the settlement when you save." data-keep-roster>'
              + esc(t('Save to settlement')) + '</label>');
          } catch (error) { roster.textContent = error.message; }
        };
        roster.parentElement.addEventListener('toggle', () => {
          if (roster.parentElement.open && !roster.hasChildNodes()) load();
        });
        if (roster.parentElement.open) load();
        roster.oninput = event => {if (!event.target.hasAttribute('data-keep-roster')) rosterDirty = true;};
      }
      body.onclick = event => {
        const button = event.target.closest('button');
        if (!button) return;
        if (button.hasAttribute('data-add-link')) {
          const target = entries.find(row => row.id === body.querySelector('[data-target]').value);
          if (target && !Array.from(body.querySelectorAll('[data-links] [data-id]')).some(el => el.dataset.id === target.id))
            body.querySelector('[data-links]').insertAdjacentHTML('beforeend', linkRow({...target, relation: ''}));
        } else if (button.hasAttribute('data-remove-row')) {
          if (roster?.contains(button)) rosterDirty = true;
          button.parentElement.remove();
        } else if (button.hasAttribute('data-add-row')) {
          const group = button.closest('[data-roster-group]').dataset.rosterGroup;
          button.insertAdjacentHTML('beforebegin', rosterRow(group, group === 'smithies' ? '' : {count: 1}));
          rosterDirty = true;
        }
      };
      function changes() {
        const edits = [];
        for (const input of body.querySelectorAll('[data-field]')) {
          const field = fields[Number(input.dataset.field)];
          if (body.querySelector('[data-reset="' + input.dataset.field + '"]')?.checked) edits.push([field.path, undefined]);
          else if (input.value !== String(field.value ?? '')) {
            const value = input.value.trim();
            edits.push([field.path, field.numeric && value ? Number(value) : value || (field.path[0] === 'dossier_pages' && !field.numeric ? '' : undefined)]);
          }
        }
        for (const list of body.querySelectorAll('[data-goods]')) {
          const field = fields[Number(list.dataset.goods)];
          if (![...list.querySelectorAll('input')].some(input => input.checked !== input.defaultChecked)) continue;
          const kept = Array.from(list.querySelectorAll('input:checked'), input => input.value);
          edits.push([[...field.path, 'added'], kept.filter(id => !field.generated.includes(id))],
                     [[...field.path, 'removed'], field.generated.filter(id => !kept.includes(id))]);
        }
        const remaining = new Set();
        for (const link of body.querySelectorAll('.dossier-link')) {
          const key = link.dataset.id, input = link.querySelector('textarea');
          remaining.add(key);
          if (!links.some(row => row.id === key) || input.value !== input.defaultValue)
            edits.push([['dossier_pages', id, 'connections', key], input.value.trim()]);
        }
        for (const link of links) if (!remaining.has(link.id))
          edits.push([['dossier_pages', id, 'connections', link.id], null]);
        if (roster && sheet && (roster.querySelector('[data-keep-roster]')?.checked || rosterDirty))
          edits.push([['settlements', place, 'town_roster'], collectRoster(roster, sheet)]);
        return edits;
      }
      const stop = root.CartoVoxClose?.watch(dialog, () => dialog.open && (save.disabled || changes().length)
        && ['Dossier of {name} in Gazetteer', {name: page.name}], manual => {
        if (manual && !save.disabled) form.requestSubmit();
        return root.CartoVoxClose.idle(() => save.disabled);
      });
      if (stop) dialog.addEventListener('close', stop, {once: true});
      root.CartoVoxClose?.guard(dialog, () => !save.disabled && changes().length);
      form.onsubmit = async event => {
        event.preventDefault();
        if (save.disabled) return;
        const edits = changes();
        if (!edits.length) {dialog.close(); return;}
        save.disabled = close.disabled = true;
        const preventClose = e => e.preventDefault();
        dialog.addEventListener('cancel', preventClose);
        status.textContent = t('Saving…');
        try {
          await root.AtlasHelpers.updateLoreOverrides({fetch: request, label: page.name}, worldId, overrides => {
            for (const [path, value] of edits) {
              const at = document => path.reduce((row, key) => Array.isArray(row)
                ? row.find(item => item.id === key) : row?.[key], document);
              const old = JSON.stringify(at(baseline.overrides));
              const current = JSON.stringify(at(overrides));
              if (current !== old && current !== JSON.stringify(value))
                throw Error(t('This entry changed while you were editing.'));
              writePath(overrides, path, value);
            }
            const specialties = overrides.markets?.town_specialties;
            if (specialties?.[place] && !specialties[place].name && !specialties[place].description)
              delete specialties[place];
          });
          dialog.close();
          document.dispatchEvent(new CustomEvent('cartovox:dossier-saved', {detail: {worldId, id, ringId}}));
          await onSave?.();
        } catch (error) {status.textContent = error.message;}
        finally {save.disabled = close.disabled = false; dialog.removeEventListener('cancel', preventClose);}
      };
    } catch (error) {status.textContent = error.message;}
  }

  root.AtlasDossierEditor = {open, rosterOf};
  if (typeof module !== 'undefined' && module.exports) module.exports = {writePath, rosterOf};
}(globalThis));
