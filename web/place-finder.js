/* A field notebook for finding and keeping places; dossiers and map focus keep
   their existing owners. Saved lists never silently drop missing references. */
(function attach(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasPlaceFinder = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';
  // A figure from toFixed in the reader's decimal mark (web/formatting.js).
  const decimalText = figure => globalThis.AtlasFormatting?.localDecimal?.(figure) ?? figure;
  // A figure as the reader's language writes it (web/formatting.js): an
  // English interface keeps en-US's own "2,000".
  const localeNumber = (value, options) => (globalThis.AtlasFormatting?.localeString
    ?? ((number, given) => number.toLocaleString('en-US', given)))(value, options);
  // A figure that rounds to nothing has no sign: -0.0 reads 0.0 (web/formatting.js).
  const unsignedZero = text => (/^-[0.]+$/.test(text) ? text.slice(1) : text);
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  function create({document: doc, state, fetch: request, escapeHtml: esc, model, focusMap, openDossier, captureExtent, restoreExtent}) {
    const node = id => doc.getElementById(`finder-${id}`);
    const dialog = () => doc.getElementById('place-finder');
    const listeners = [];
    let initialized = false, world = null, catalog = null, saved = null, loading = false, saving = false;
    let typingTimer = null;
    let generation = 0, saveGeneration = 0, criteria = {}, selection = new Map(), selectedList = '', mode = 'results', page = 0;
    const current = token => token === generation && world === state.activeWorldId && dialog().open;
    const status = message => { node('status').textContent = t(message); };
    const savedStatus = message => { node('save-status').textContent = t(message); };
    const entry = id => catalog?.entries.find(row => row.id === id);
    const list = () => saved?.shortlists.find(row => row.id === selectedList);
    const controls = () => [...node('filters').querySelectorAll('[data-criterion]')];
    function fillCriteria() {
      for (const control of controls()) control.value = criteria[control.dataset.criterion] ?? '';
    }
    function readCriteria() {
      const result = {};
      for (const control of controls()) {
        if (control.value === '') continue;
        result[control.dataset.criterion] = control.type === 'number' ? Number(control.value) : control.value;
      }
      for (const [key, label] of model.METRICS) {
        if (result[`${key}_min`] != null && result[`${key}_max`] != null && result[`${key}_min`] > result[`${key}_max`]) {
          throw new Error(t('{label}: the minimum must not exceed the maximum.', { label }));
        }
      }
      return result;
    }
    function option(value, name) { return `<option value="${esc(value)}">${esc(name)}</option>`; }
    function options() {
      const kinds = new Map(), realms = new Map(), biomes = new Set();
      for (const row of catalog.entries) {
        kinds.set(row.kind, row.kind_label);
        if (row.facts.realm) realms.set(row.facts.realm.id, row.facts.realm.name);
        if (row.facts.biome) biomes.add(row.facts.biome);
      }
      for (const [key, values] of [['kind', kinds], ['realm', realms], ['biome', new Map([...biomes].map(value => [value, value]))]]) {
        // Obsolete criteria remain visible when a saved list is reopened.
        if (criteria[key] && !values.has(criteria[key])) values.set(criteria[key], t('{name} (no longer available)', { name: criteria[key] }));
        node(key).innerHTML = option('', t('Any')) + [...values].sort((a, b) => a[1].localeCompare(b[1])).map(([id, name]) => option(id, name)).join('');
      }
      for (const control of controls()) {
        const key = control.dataset.criterion.replace(/_(min|max)$/, '');
        control.disabled = key in catalog.coverage && !catalog.coverage[key] && criteria[control.dataset.criterion] == null;
        control.title = control.disabled ? t('No saved evidence for this criterion in this world.') : '';
      }
      for (const [key] of model.METRICS) node(`${key}-coverage`).textContent = t('{count} places with saved evidence', { count: catalog.coverage[key] });
      const counts = new Map();
      for (const row of catalog.entries) counts.set(row.kind, (counts.get(row.kind) || 0) + 1);
      kindRows = [...kinds].map(([id, name]) => [id, name, counts.get(id) || 0])
        .sort((a, b) => b[2] - a[2] || a[1].localeCompare(b[1]));
      fillCriteria();
    }
    /* The commonest kinds as one row of chips under the name field:
       "Settlement 441". Every kind (a world has twenty or more) stays in the
       select under More filters; a rarer one chosen there joins the row. */
    const KIND_CHIPS = 6;
    let kindRows = [], kindsShown = '';
    function renderKinds() {
      const shown = kindRows.slice(0, KIND_CHIPS);
      const chosen = kindRows.find(([id]) => id === criteria.kind);
      if (chosen && !shown.includes(chosen)) shown.push(chosen);
      const key = shown.map(([id]) => id).join('|');
      if (key !== kindsShown) {
        kindsShown = key;
        node('kinds').innerHTML = (catalog ? [['', t('All'), catalog.entries.length], ...shown] : [])
          .map(([id, name, count]) => `<button type="button" class="finder-kind" data-kind="${esc(id)}" aria-pressed="false" data-i18n-attrs="data-tip" data-tip="${id ? 'Show places of this kind.' : 'Include every kind of place.'}">${
            esc(name)} <span>${esc(localeNumber(count))}</span></button>`).join('')
          + (kindRows.length > shown.length
            ? `<button type="button" class="finder-kind is-more" data-more-kinds aria-controls="finder-more">${esc(t('More kinds…'))}</button>` : '');
      }
      syncKinds();
    }
    /* Where a place sits on the whole map, as a dot on a 2:1 thumbnail of
       the relief (world/map_thumbnails.py): a globe's latitude and
       longitude only; a disc's or flat sheet's place keeps its icon. */
    let locatorSource = '';
    function locatorFor(found) {
      if (!locatorSource || found.hub || !Number.isFinite(found.lat) || !Number.isFinite(found.lon)) return '';
      const left = ((found.lon + 180) / 360) * 100, top = ((90 - found.lat) / 180) * 100;
      return `<span class="finder-locator" aria-hidden="true" style="background-image:url('${esc(locatorSource)}')"><i style="left:${
        Number(left.toFixed(1))}%;top:${Number(top.toFixed(1))}%"></i></span>`;
    }
    function syncKinds() {
      for (const chip of node('kinds')?.querySelectorAll?.('[data-kind]') || []) {
        chip.setAttribute('aria-pressed', String((criteria.kind || '') === chip.dataset.kind));
      }
    }
    function updateSavedControls() {
      node('saved').innerHTML = option('', t('Unsaved selection')) + (saved?.shortlists || []).map(row => option(row.id, `${row.name} · ${row.places.length}`)).join('');
      node('saved').value = selectedList;
      node('saved').disabled = saving || !saved;
      node('name').disabled = saving;
      node('save-new').disabled = saving || !saved || !selection.size;
      node('update').disabled = saving || !saved || !selectedList || !selection.size;
      node('delete').disabled = saving || !saved || !selectedList;
      node('clear-selection').disabled = saving || !selection.size;
      node('restore-criteria').disabled = !list();
      node('reload-lists').disabled = saving;
      node('shortlist-tab').textContent = t('Shortlist · {count}', { count: selection.size });
      node('selection-count').textContent = t('{count} selected · up to 200 places per list', { count: selection.size });
    }
    /* Where a place is: on a disc world, so far from the hub on a bearing,
       as the disc's map reads it (world/place_finder.py); on a flat sheet,
       km from the middle; else its degrees. */
    function where(found) {
      if (found.hub) {
        const values = { distance: localeNumber(Math.round(found.hub.distance_km)),
          bearing: Math.round(found.hub.bearing_deg) };
        return globalThis.AtlasInterfaceLanguage?.t('{distance} km from the hub, bearing {bearing}°', values)
          ?? `${values.distance} km from the hub, bearing ${values.bearing}°`;
      }
      const sheet = globalThis.AtlasFlatSheet;
      if (sheet && Number(sheet.width_km) > 0 && Number(sheet.height_km) > 0
          && Number.isFinite(found.lat) && Number.isFinite(found.lon)) {
        const east = (found.lon + 180) / 360 * Number(sheet.width_km) - Number(sheet.width_km) / 2;
        const north = found.lat / 90 * (Number(sheet.height_km) / 2);
        const values = { east: localeNumber(Math.round(Math.abs(east))),
          north: localeNumber(Math.round(Math.abs(north))) };
        if (east >= 0) {
          return north >= 0
            ? t('{east} km east and {north} km north of the middle', values)
            : t('{east} km east and {north} km south of the middle', values);
        }
        return north >= 0
          ? t('{east} km west and {north} km north of the middle', values)
          : t('{east} km west and {north} km south of the middle', values);
      }
      return `${decimalText(unsignedZero(found.lat.toFixed(2)))}°, ${decimalText(unsignedZero(found.lon.toFixed(2)))}°`;
    }
    /* One calm row a place: where it is on the map, its name, what it is
       and the one reading that places it (realm, else biome); the rest of
       the readings fold under it. */
    function card(row) {
      const id = row.id, found = entry(id), checked = selection.has(id);
      const icon = ['cities', 'regionplaces'].includes(found?.kind) ? 'sc-settlement' : ['rivers', 'lakes', 'waters', 'oceans'].includes(found?.kind) ? 'wc-water' : 'sc-mountains';
      const readings = found ? model.evidence(found) : [];
      const setting = found?.facts?.realm?.name || found?.facts?.biome || '';
      const line = found ? [found.ring_name, found.kind_label, setting].filter(Boolean).join(' · ') : t('Missing place');
      return `<article class="finder-place" data-place-id="${esc(id)}">
        <div class="finder-place-heading">
          ${(found && locatorFor(found)) || `<svg class="icon" aria-hidden="true"><use href="#i-${icon}"/></svg>`}
          <div><h3>${esc(found?.name || row.name)}</h3><p>${esc(line)}</p></div>
          <label class="finder-keep" data-i18n-attrs="data-tip" data-tip="Add or remove this place from your shortlist."><input type="checkbox" data-select-place="${esc(id)}" ${checked ? 'checked' : ''} aria-label="${esc(t('Keep {name}', { name: found?.name || row.name }))}" ${saving ? 'disabled' : ''}/><span data-i18n="Keep">Keep</span></label></div>
        ${found ? `<div class="finder-place-actions"><button type="button" class="btn btn-ghost btn-sm" data-place-action="map" data-tip="Show this place on the world map" data-i18n-attrs="data-tip" data-i18n="Show on map ↗">Show on map ↗</button><button type="button" class="btn btn-ghost btn-sm" data-place-action="dossier" data-tip="Read the entry for this place." data-i18n-attrs="data-tip" data-i18n="Dossier">Dossier</button>
            ${readings.length ? `<details class="finder-readings"><summary>${esc(t('Readings here · {where}', { where: where(found) }))}</summary><dl>${readings.map(([label, value, source]) => `<div><dt>${esc(t(label))}</dt><dd title="${esc(source)}">${esc(value)}</dd></div>`).join('')}</dl></details>` : ''}</div>`
          : `<p>${esc(t('This saved place has no current map pin. Its reference is kept; uncheck Keep to remove it.'))}</p>`}
      </article>`;
    }
    function render({resetScroll = false} = {}) {
      updateSavedControls();
      // The name and the kind are on show; More filters counts the rest.
      const folded = Object.keys(criteria).filter(key => key !== 'q' && key !== 'kind').length;
      node('filter-toggle').textContent = folded ? t('More filters · {count}', { count: folded }) : t('More filters');
      renderKinds();
      node('results-tab').setAttribute('aria-pressed', String(mode === 'results'));
      node('shortlist-tab').setAttribute('aria-pressed', String(mode === 'shortlist'));
      node('shortlist-tools').hidden = mode !== 'shortlist';
      const matches = model.match(catalog?.entries || [], criteria);
      const rows = mode === 'shortlist' ? [...selection].map(([id, name]) => ({id, name})) : matches.rows;
      page = Math.max(0, Math.min(page, Math.ceil(rows.length / 30) - 1));
      node('count').textContent = mode === 'shortlist' ? t('{count} kept places', { count: localeNumber(rows.length) })
        : matches.unknown ? t('{count} matches · {unknown} more lack evidence for these criteria', {
          count: localeNumber(rows.length), unknown: localeNumber(matches.unknown) })
          : rows.length === 1 ? t('1 match') : t('{count} matches', { count: localeNumber(rows.length) });
      node('results').innerHTML = rows.slice(page * 30, (page + 1) * 30).map((row, index) => card(row, page * 30 + index)).join('')
        || `<p class="finder-empty">${esc(loading ? t('Reading the world’s field notes…') : mode === 'shortlist' ? t('A coastline for your opening scene? A town on the edge of winter? Keep places from the results to collect them here.') : t('No places match all these criteria. Widen a range or clear the filters. Unknown readings never count as a match.'))}</p>`;
      node('previous').disabled = page === 0; node('next').disabled = (page + 1) * 30 >= rows.length;
      node('pagination').hidden = rows.length <= 30;
      node('page').textContent = `${page + 1} / ${Math.max(1, Math.ceil(rows.length / 30))}`;
      if (resetScroll) node('results').scrollTop = 0;
    }
    async function response(url, init) {
      const result = await request(url, init); const value = await result.json();
      if (!result.ok) throw new Error(value.error || t('Could not read this world. Try Reload places.'));
      return value;
    }
    async function reloadLists() {
      const token = ++saveGeneration, worldId = world;
      saving = true; updateSavedControls();
      try {
        const value = await response(`/api/worlds/${encodeURIComponent(worldId)}/place-shortlists`);
        if (token !== saveGeneration || worldId !== state.activeWorldId || !dialog().open) return;
        saved = value;
        if (!list()) selectedList = '';
        savedStatus('Saved lists reloaded. Your current selection is still here.');
      } catch (error) {
        if (token === saveGeneration && worldId === state.activeWorldId && dialog().open) { saved = null; savedStatus(error.message); }
      } finally {
        if (token === saveGeneration && worldId === state.activeWorldId && dialog().open) { saving = false; render(); }
      }
    }
    async function reload() {
      const token = ++generation; loading = true; node('reload').disabled = true; status('Reading named places and saved geography…');
      try {
        const value = await response(`/api/worlds/${encodeURIComponent(world)}/place-finder`);
        if (!current(token)) return;
        catalog = value; options();
        node('world').textContent = value.world_name;
        status(value.warnings.join(' ') || t('{count} named places to search.', { count: localeNumber(value.entries.length) }));
      } catch (error) { if (current(token)) { catalog = null; status(error.message); } }
      finally { if (current(token)) { loading = false; node('reload').disabled = false; render(); } }
    }
    function syncButton() {
      const button = doc.getElementById('btn-place-finder');
      if (!button) return;
      const isOpen = Boolean(dialog()?.open);
      button.classList?.toggle?.('is-active', isOpen);
      button.setAttribute?.('aria-expanded', String(isOpen));
    }
    /* The page behind a modal dialog is inert, so its dock button could not
       put the dialog away again: a click on the backdrop over that button
       does, as a click on the button itself would. */
    function backdropOverButton(event, button) {
      const panel = dialog();
      if (event.target !== panel || !button?.getBoundingClientRect) return false;
      const inside = (box, x, y) => box.width > 0 && x >= box.left && x <= box.right && y >= box.top && y <= box.bottom;
      return !inside(panel.getBoundingClientRect(), event.clientX, event.clientY)
        && inside(button.getBoundingClientRect(), event.clientX, event.clientY);
    }
    let lastResult = null;
    function showReturn(show) {
      if (node('return')) node('return').hidden = !show;
    }
    function returnToResults() {
      if (!lastResult || world !== state.activeWorldId) return;
      const {id, top, dialogTop, extent} = lastResult;
      if (extent) restoreExtent?.(extent);
      showReturn(false);
      dialog().showModal();
      syncButton();
      const results = node('results');
      const row = [...results.querySelectorAll('[data-place-id]')].find(el => el.dataset.placeId === id);
      results.querySelector('[aria-current]')?.removeAttribute('aria-current');
      row?.setAttribute('aria-current', 'true');
      row?.querySelector('[data-place-action="map"]')?.focus({preventScroll:true});
      results.scrollTop = top;
      dialog().scrollTop = dialogTop;
    }
    async function open() {
      showReturn(false);
      if (dialog()?.open) { close(); return; }
      if (world !== state.activeWorldId) {
        world = state.activeWorldId; catalog = null; saved = null; criteria = {}; selection = new Map(); selectedList = ''; page = 0; mode = 'results'; node('name').value = '';
        kindRows = []; kindsShown = null;
      }
      dialog().showModal(); syncButton(); node('confirm-delete').hidden = true;
      // Finding a place starts with typing it. The dialog's own first stop is
      // its close button; compact layouts fold the fields away, so only a
      // field on screen takes the focus.
      if (node('query')?.offsetParent) node('query').focus();
      const preview = doc.getElementById('active-map-img');
      node('map-preview').src = preview?.currentSrc || preview?.src || '';
      const relief = (state.mapCatalog || []).find(row => row.id === 'relief');
      locatorSource = globalThis.AtlasMapCatalog?.thumbnailUrl?.(world, relief) || '';
      render({resetScroll: true});
      if (!world) { status('Open a saved world to find places.'); return; }
      await Promise.allSettled([reload(), reloadLists()]);
    }
    function close() {
      globalThis.clearTimeout(typingTimer);
      generation += 1; saveGeneration += 1; loading = false; saving = false;
      dialog().close(); syncButton(); doc.getElementById('btn-place-finder')?.focus();
    }
    async function mutate(action) {
      if (saving || !saved || world !== state.activeWorldId) return;
      const token = ++saveGeneration, worldId = world;
      saving = true; render(); savedStatus('Saving shortlist…');
      try {
        const value = await response(`/api/worlds/${encodeURIComponent(worldId)}/place-shortlists`, {
          method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({
            action, revision: saved.revision, id: selectedList, name: node('name').value.trim(), criteria, places: [...selection.keys()],
          }),
        });
        if (token !== saveGeneration || worldId !== state.activeWorldId || !dialog().open) return;
        saved = value;
        if (action === 'create') selectedList = value.shortlists.at(-1).id;
        if (action === 'delete') { selectedList = ''; node('name').value = ''; }
        node('confirm-delete').hidden = true;
        savedStatus(action === 'delete' ? 'List deleted. Your current selection is still here.' : 'Shortlist saved with this world and its project backup.');
      } catch (error) {
        if (token === saveGeneration && worldId === state.activeWorldId && dialog().open) savedStatus(error.message);
      } finally {
        if (token === saveGeneration && worldId === state.activeWorldId && dialog().open) {
          saving = false; render(); node(action === 'delete' ? 'name' : selectedList ? 'update' : 'save-new').focus();
        }
      }
    }
    function filterAsTyped() {
      globalThis.clearTimeout(typingTimer);
      // A catalogue response can rebuild the controls during the debounce.
      // Keep the draft criteria before deferring the result list.
      try { criteria = readCriteria(); }
      catch (error) { status(error.message); return; }
      typingTimer = globalThis.setTimeout(() => {
        typingTimer = null;
        if (!dialog().open) return;
        page = 0; mode = 'results'; render({resetScroll: true});
      }, 250);
    }
    function listen(target, type, fn) { target.addEventListener(type, fn); listeners.push(() => target.removeEventListener(type, fn)); }
    function init() {
      if (initialized) return; initialized = true;
      node('ranges').innerHTML = model.METRICS.map(([key, label, unit, min, max]) => `<fieldset><legend>${esc(label)} <span>${esc(unit)}</span></legend>
        <div class="finder-range">${['min', 'max'].map(bound => `<label><span>${esc(bound === 'min' ? t('Min') : t('Max'))}</span><input type="number" step="0.001" min="${min}" max="${max}" data-criterion="${key}_${bound}" aria-label="${esc(bound === 'min' ? t('{label} minimum', { label }) : t('{label} maximum', { label }))}"/></label>`).join('')}</div>
        <small id="finder-${key}-coverage"></small></fieldset>`).join('');
      listen(doc.getElementById('btn-place-finder'), 'click', open);
      listen(node('return'), 'click', returnToResults);
      if (doc.defaultView) listen(doc.defaultView, 'cartovox:world-opened', () => {
        if (world !== state.activeWorldId) showReturn(false);
      });
      listen(node('close'), 'click', close);
      listen(dialog(), 'cancel', event => { event.preventDefault(); close(); });
      listen(dialog(), 'close', syncButton);
      listen(dialog(), 'click', event => { if (backdropOverButton(event, doc.getElementById('btn-place-finder'))) close(); });
      syncButton();
      listen(node('reload'), 'click', reload);
      listen(node('reload-lists'), 'click', reloadLists);
      listen(node('clear-selection'), 'click', () => {
        selection.clear(); page = 0; render({resetScroll: true});
        savedStatus('Selection cleared. Saved lists are unchanged.'); node('saved').focus();
      });
      listen(node('filter-toggle'), 'click', () => {
        const expanded = node('filter-toggle').getAttribute('aria-expanded') !== 'true';
        node('filter-toggle').setAttribute('aria-expanded', String(expanded));
        dialog().dataset.filtersOpen = String(expanded);
      });
      listen(node('filters'), 'submit', event => {
        event.preventDefault();
        globalThis.clearTimeout(typingTimer);
        try {
          criteria = readCriteria(); page = 0; mode = 'results'; render({resetScroll: true});
          node('filter-toggle').setAttribute('aria-expanded', 'false'); dialog().dataset.filtersOpen = 'false';
          node('count').focus(); status('Showing places that match every criterion.');
        }
        catch (error) { status(error.message); }
      });
      // The matches follow the fields as they are typed: a name filtered
      // nothing until Find places was pressed (fresh-eyes walk, Delta V16).
      listen(node('filters'), 'input', filterAsTyped);
      // A kind chip filters at once, as its select does.
      listen(node('kinds'), 'click', event => {
        if (event.target.closest?.('[data-more-kinds]')) {
          node('filter-toggle').setAttribute('aria-expanded', 'true');
          dialog().dataset.filtersOpen = 'true';
          node('kind').focus();
          return;
        }
        const chip = event.target.closest?.('[data-kind]');
        if (!chip) return;
        globalThis.clearTimeout(typingTimer);
        node('kind').value = chip.dataset.kind;
        try { criteria = readCriteria(); }
        catch (error) { status(error.message); return; }
        page = 0; mode = 'results'; render({resetScroll: true});
      });
      listen(node('clear'), 'click', () => { criteria = {}; fillCriteria(); page = 0; mode = 'results'; if (catalog) options(); render({resetScroll: true}); });
      for (const tab of ['results', 'shortlist']) listen(node(`${tab}-tab`), 'click', () => {
        globalThis.clearTimeout(typingTimer);
        mode = tab; page = 0; render({resetScroll: true});
      });
      for (const [id, delta] of [['previous', -1], ['next', 1]]) listen(node(id), 'click', () => { page += delta; render({resetScroll: true}); node('count').focus(); });
      listen(node('results'), 'change', event => {
        const id = event.target.dataset.selectPlace; if (!id || saving) return;
        if (event.target.checked) {
          if (selection.size >= 200) { event.target.checked = false; status('A shortlist keeps up to 200 places.'); return; }
          selection.set(id, entry(id).name);
        } else selection.delete(id);
        if (mode === 'shortlist') { render(); node('count').focus(); } else updateSavedControls();
      });
      listen(node('results'), 'click', async event => {
        const button = event.target.closest('[data-place-action]');
        const row = button && entry(button.closest('[data-place-id]').dataset.placeId);
        if (!row || world !== state.activeWorldId) return;
        lastResult = {id: row.id, top: node('results').scrollTop, dialogTop: dialog().scrollTop,
          extent: button.dataset.placeAction === 'map' ? captureExtent?.() : null};
        close();
        if (button.dataset.placeAction === 'map') {
          if (row.ring_id && globalThis.AtlasFlatWorldMap?.instance?.switchRing) {
            try { await globalThis.AtlasFlatWorldMap.instance.switchRing(row.ring_id); } catch (_) { /* keep going */ }
          }
          await focusMap(row);
          showReturn(world === state.activeWorldId);
        } else await openDossier(row.id);
      });
      listen(node('saved'), 'change', () => {
        selectedList = node('saved').value; const savedList = list();
        if (savedList) {
          selection = new Map(savedList.places.map(row => [row.id, row.name])); node('name').value = savedList.name;
          criteria = {...savedList.criteria}; if (catalog) options();
        }
        node('confirm-delete').hidden = true; page = 0; render({resetScroll: true});
        savedStatus(savedList ? 'Saved places and search filters loaded.' : 'Your selection is ready to save as a new list.');
      });
      listen(node('restore-criteria'), 'click', () => { if (!list()) return; criteria = {...list().criteria}; if (catalog) options(); mode = 'results'; page = 0; render({resetScroll: true}); });
      listen(node('save-new'), 'click', () => mutate('create'));
      listen(node('update'), 'click', () => mutate('update'));
      listen(node('delete'), 'click', () => { node('confirm-delete').hidden = false; node('confirm-delete-button').focus(); });
      listen(node('cancel-delete'), 'click', () => { node('confirm-delete').hidden = true; node('delete').focus(); });
      listen(node('confirm-delete-button'), 'click', () => mutate('delete'));
    }
    function dispose() { globalThis.clearTimeout(typingTimer); generation += 1; saveGeneration += 1; for (const remove of listeners.splice(0)) remove(); initialized = false; }
    return {init, dispose, open};
  }
  return {create};
}));
