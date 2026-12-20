/* Species and creatures: the author's bestiary and every species the world
   can map, as the Lands browser lists natural regions -- a list with a
   search, each entry opening a page, and an Edit that hands it to the editor
   that already owns it (the bestiary in a dialog here, the species editor
   behind the Species & varieties map). Renders itself, because the
   Compendium markdown pipeline sanitises the buttons away. */
(function attachAtlasSpeciesBrowser(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasSpeciesBrowser = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function speciesBrowserModule() {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));
  const sayAll = value => globalThis.AtlasInterfaceLanguage?.sayAll?.(value) ?? value;

  // The kinds a species can be, in the order the list groups them, and the
  // lairs a bestiary creature can keep to (world/author_species.py,
  // world/bestiary.py).
  const KIND_ORDER = Object.freeze(['animal', 'plant', 'sea', 'fungus', 'parasite']);
  const KIND_LABELS = Object.freeze({
    animal: 'Animal', plant: 'Plant', sea: 'Sea creature',
    fungus: 'Fungus', parasite: 'Parasite',
  });
  const LAIR_LABELS = Object.freeze({
    '': 'No lair', cave: 'A cave', crag: 'A high crag',
    forest: 'Deep forest', water: 'Rivers and lakes',
  });

  function create(context = {}) {
    const doc = context.document || {};
    const state = context.state || {};
    const request = context.fetch || globalThis.fetch?.bind(globalThis);
    const host = context.host || (() => doc.getElementById?.('dossier-content'));
    const cache = {
      world: null, creatures: null, species: null, builtins: null,
      revision: 0, error: '', pending: null,
    };
    let initialized = false;
    // The row that opened the page, so Back puts the keyboard back on it.
    let returnTo = '';

    const worldId = () => state.activeWorldId || '';
    const query = () => String(state.codexSearchQuery || '').trim().toLowerCase();

    function el(tag, className = '', text = null) {
      const node = doc.createElement(tag);
      if (className) node.className = className;
      if (text !== null) node.textContent = String(text);
      return node;
    }

    function kindLabel(kind) {
      return t(KIND_LABELS[kind] || 'Creature');
    }

    function domainLabel(domain) {
      return domain === 'sea' ? t('Sea') : t('Land');
    }

    function matchesRow(row, needle, creature = false) {
      if (!needle) return true;
      return [
        row?.name, row?.note, row?.description, row?.kind,
        KIND_LABELS[row?.kind] ? t(KIND_LABELS[row.kind]) : '',
        ...(row?.uses || []),
      ].some(value => String(value || '').toLowerCase().includes(needle));
    }

    function speciesRows() {
      return [...(cache.species || []), ...(cache.builtins || [])];
    }

    function authoredIds() {
      return new Set((cache.species || []).map(row => row.id));
    }

    function groupedSpecies(rows) {
      const groups = new Map();
      for (const row of rows) {
        const kind = KIND_LABELS[row?.kind] ? row.kind : 'animal';
        if (!groups.has(kind)) groups.set(kind, []);
        groups.get(kind).push(row);
      }
      const order = [...KIND_ORDER, ...[...groups.keys()].filter(kind => !KIND_ORDER.includes(kind))];
      return order.filter(kind => groups.has(kind)).map(kind => ({
        kind,
        rows: groups.get(kind).sort((left, right) =>
          String(left.name || '').localeCompare(String(right.name || ''))),
      }));
    }

    function referenceRows() {
      const rows = context.authoredLoreRows?.() || [];
      const needle = query();
      return rows.filter(row => !needle || [
        row?.title, row?.category_label, row?.excerpt,
      ].some(value => String(value || '').toLowerCase().includes(needle)));
    }

    function entry() {
      return state.activeSpeciesEntry || null;
    }

    function findCreature(id) {
      return (cache.creatures || []).find(row => row.id === id) || null;
    }

    function findSpecies(id) {
      return speciesRows().find(row => row.id === id) || null;
    }

    function resetForWorld(world) {
      cache.world = world;
      cache.creatures = null;
      cache.species = null;
      cache.builtins = null;
      cache.revision = 0;
      cache.error = '';
      cache.pending = null;
    }

    async function readJson(path) {
      if (typeof request !== 'function') throw new Error(t('The species and creatures could not be read.'));
      const response = await request(path, { cache: 'no-store' });
      const body = await response.json().catch(() => ({}));
      const said = sayAll(body) || {};
      if (!response.ok) {
        throw new Error(said.error || body.error || t('The species and creatures could not be read.'));
      }
      return body;
    }

    function load() {
      const world = worldId();
      if (!world) return Promise.resolve(null);
      if (cache.world !== world) resetForWorld(world);
      cache.error = '';
      const base = `/api/worlds/${encodeURIComponent(world)}`;
      const job = Promise.all([
        readJson(`${base}/bestiary`),
        readJson(`${base}/wildlife`),
      ]).then(([bestiary, wildlife]) => {
        if (cache.world !== world || worldId() !== world) return;
        cache.creatures = Array.isArray(bestiary.creatures) ? bestiary.creatures : [];
        cache.revision = Number(bestiary.revision) || 0;
        cache.species = Array.isArray(wildlife.species) ? wildlife.species : [];
        cache.builtins = Array.isArray(wildlife.builtins) ? wildlife.builtins : [];
        cache.error = '';
      }).catch(error => {
        if (cache.world === world) {
          cache.error = error?.message || t('The species and creatures could not be read.');
        }
      }).finally(() => {
        if (cache.pending === job) cache.pending = null;
        if (worldId() === world && state.activeCodexView === 'species') render();
      });
      cache.pending = job;
      return job;
    }

    function forgot() {
      if (cache.pending) return;
      const world = worldId();
      if (!world) return;
      cache.world = null;
      resetForWorld(world);
      if (state.activeCodexView === 'species') render();
    }

    function messagePage(text, options = {}) {
      const page = el('article', 'lands-browser species-browser');
      const line = el('p', options.error ? 'lands-empty' : 'species-browser-lead', text);
      if (options.error) line.setAttribute('role', 'alert');
      page.append(line);
      if (options.retry) {
        const retry = el('button', 'btn btn-ghost btn-sm', t('Retry'));
        retry.type = 'button';
        retry.setAttribute('data-species-retry', '');
        page.append(retry);
      }
      return page;
    }

    function countLine(shown, total) {
      if (query()) {
        return t('{count} of {total} species and creatures match this search.',
          { count: shown, total });
      }
      return t('{species} species · {creatures} creatures', {
        species: speciesRows().length, creatures: (cache.creatures || []).length,
      });
    }

    function rowButton(label, meta, attributes) {
      const button = el('button', 'land-region-button');
      button.type = 'button';
      for (const [name, value] of Object.entries(attributes)) {
        button.setAttribute(name, String(value));
      }
      button.append(el('span', 'land-region-name', label));
      if (meta) button.append(el('span', 'land-region-meta', meta));
      return button;
    }

    function listItem(button) {
      const item = el('li');
      item.append(button);
      return item;
    }

    function section(title, count, emptyText, build) {
      const group = el('section', 'landform-group');
      const heading = el('h2', '', title);
      if (Number.isFinite(count)) heading.append(el('span', 'landform-count', String(count)));
      group.append(heading);
      if (build) build(group);
      else if (emptyText) group.append(el('p', 'lands-empty', emptyText));
      return group;
    }

    function creaturesSection(needle) {
      const rows = (cache.creatures || []).filter(row => matchesRow(row, needle, true));
      if (!rows.length && needle) return null;
      return section(t('Your creatures'), rows.length, t('No creatures yet. Add one to give it a range.'), group => {
        if (rows.length) {
          const list = el('ul', 'land-region-list');
          rows.forEach(row => list.append(listItem(rowButton(row.name, [
            t('Danger {rating} of 5', { rating: Number(row.danger) || 1 }),
            t(LAIR_LABELS[row.lair] || LAIR_LABELS['']),
            Number.isFinite(Number(row.range_share))
              ? t('{share}% of the land', { share: (Number(row.range_share) * 100).toFixed(1) }) : '',
          ].filter(Boolean).join(' · '), { 'data-species-creature': row.id }))));
          group.append(list);
        }
        const add = el('button', 'btn btn-ghost btn-sm', t('Add a creature'));
        add.type = 'button';
        add.setAttribute('data-species-new-creature', '');
        group.append(add);
      });
    }

    function speciesSection(needle) {
      const rows = speciesRows().filter(row => matchesRow(row, needle));
      if (!rows.length) return null;
      const authored = authoredIds();
      const wrapper = el('section', 'landform-group');
      wrapper.append(el('h2', '', t('Species of this world')));
      groupedSpecies(rows).forEach(group => {
        const heading = el('h3', '', kindLabel(group.kind));
        heading.append(el('span', 'landform-count', String(group.rows.length)));
        wrapper.append(heading);
        const list = el('ul', 'land-region-list');
        group.rows.forEach(row => list.append(listItem(rowButton(
          row.name,
          `${authored.has(row.id) ? t('Written by you') + ' · ' : ''}${domainLabel(row.domain)}`,
          { 'data-species-species': row.id }))));
        wrapper.append(list);
      });
      return wrapper;
    }

    function loreSection(needle) {
      const rows = referenceRows();
      if (!rows.length) return null;
      return section(t('Your creatures and species'), rows.length, '', group => {
        const list = el('ul', 'land-region-list');
        rows.forEach(row => {
          const meta = [row.category_label, row.excerpt].filter(Boolean).join(' · ');
          list.append(listItem(rowButton(row.title || row.id, meta, { 'data-species-lore': row.id })));
        });
        group.append(list);
      });
    }

    function renderList(page) {
      const needle = query();
      const creatures = (cache.creatures || []).filter(row => matchesRow(row, needle, true));
      const species = speciesRows().filter(row => matchesRow(row, needle));
      const lore = referenceRows();
      const shown = creatures.length + species.length + lore.length;
      const total = (cache.creatures || []).length + speciesRows().length
        + (context.authoredLoreRows?.() || []).length;
      const head = el('header', 'lands-index-head');
      head.append(el('p', 'eyebrow', t('Your world’s life')));
      head.append(el('h1', '', t('Species & creatures')));
      head.append(el('p', 'lands-count', countLine(shown, total)));
      page.append(head);
      if (!shown) {
        page.append(el('p', 'lands-empty', needle
          ? t('Nothing matches this search. Try a name, a kind or a use.')
          : t('No creatures or species are recorded yet.')));
        if (!needle) {
          const add = el('button', 'btn btn-ghost btn-sm', t('Add a creature'));
          add.type = 'button';
          add.setAttribute('data-species-new-creature', '');
          page.append(add);
        }
        return;
      }
      const creaturesPart = creaturesSection(needle);
      if (creaturesPart) page.append(creaturesPart);
      const speciesPart = speciesSection(needle);
      if (speciesPart) page.append(speciesPart);
      const lorePart = loreSection(needle);
      if (lorePart) page.append(lorePart);
    }

    function backButton() {
      const back = el('button', 'land-back-button', t('Back to species and creatures'));
      back.type = 'button';
      back.setAttribute('data-species-back', '');
      return back;
    }

    function detailActions(buttons) {
      const actions = el('div', 'land-detail-actions');
      buttons.forEach(([label, attribute, id]) => {
        const button = el('button', 'land-detail-action', label);
        button.type = 'button';
        button.setAttribute(attribute, String(id));
        actions.append(button);
      });
      return actions;
    }

    function facts(rows) {
      const grid = el('dl', 'land-fact-grid');
      rows.forEach(([label, value]) => {
        if (value === null || value === undefined || value === '') return;
        const fact = el('div', 'land-fact');
        fact.append(el('dt', 'land-fact-label', label), el('dd', 'land-fact-value', value));
        grid.append(fact);
      });
      return grid;
    }

    function noteParagraphs(text) {
      const holder = el('div', 'species-browser-note');
      String(text || '').split(/\n{2,}/).filter(part => part.trim()).forEach(part => {
        holder.append(el('p', '', part.trim()));
      });
      return holder;
    }

    function renderCreature(page, row, preview = false) {
      if (!preview) page.append(backButton());
      const head = el('header', 'land-detail-head');
      head.append(el('p', 'eyebrow', t('Creature')), el('h1', '', row.name));
      page.append(head);
      if (!preview) page.append(detailActions([[t('Edit creature'), 'data-species-edit-creature', row.id]]));
      if (row.description) page.append(noteParagraphs(row.description));
      if (Number.isFinite(Number(row.range_share))) {
        const figure = el('figure', 'bestiary-range');
        const image = el('img');
        image.setAttribute('src', `/api/worlds/${encodeURIComponent(worldId())}/bestiary/range?id=${
          encodeURIComponent(row.id)}&r=${encodeURIComponent(cache.revision)}`);
        image.setAttribute('alt', t('Where {name} lives', { name: row.name }));
        image.setAttribute('width', '360');
        image.setAttribute('height', '180');
        figure.append(image);
        const caption = el('figcaption', '', [
          t('{share}% of the land', { share: (Number(row.range_share) * 100).toFixed(1) }),
          row.realms?.length ? t('Met in {realms}', { realms: row.realms.join(', ') }) : '',
          row.lairs?.length ? t('Lairs: {lairs}', { lairs: row.lairs.join(', ') }) : '',
        ].filter(Boolean).join(' · '));
        figure.append(caption);
        page.append(figure);
      }
      page.append(facts([
        [t('Danger'), t('{rating} of 5', { rating: Number(row.danger) || 1 })],
        [t('Lair'), t(LAIR_LABELS[row.lair] || LAIR_LABELS[''])],
        [t('Met in'), (row.realms || []).join(', ')],
        [t('Lairs'), (row.lairs || []).join(', ')],
      ]));
      if ((row.stats || []).length) {
        page.append(el('h2', '', t('Stats')));
        const stats = el('dl', 'species-browser-stats');
        row.stats.forEach(stat => {
          const line = el('div', 'species-browser-stat');
          line.append(el('dt', '', stat.name), el('dd', '', stat.value));
          stats.append(line);
        });
        page.append(stats);
      }
    }

    function renderSpecies(page, row) {
      const authored = authoredIds().has(row.id);
      page.append(backButton());
      const head = el('header', 'land-detail-head');
      head.append(el('p', 'eyebrow', kindLabel(row.kind)), el('h1', '', row.name));
      page.append(head);
      page.append(detailActions([
        [authored ? t('Edit species') : t('Duplicate species'), 'data-species-edit-species', row.id],
        [t('Open full page'), 'data-species-page', row.id],
        [t('Show on map'), 'data-species-map', row.id],
      ]));
      if (row.note) page.append(noteParagraphs(row.note));
      page.append(facts([
        [t('Kind'), kindLabel(row.kind)],
        [t('Habitat'), domainLabel(row.domain)],
        [t('Uses'), (row.uses || []).join(', ')],
      ]));
    }

    function renderEntry(page, selected) {
      const row = selected.kind === 'creature' ? findCreature(selected.id) : findSpecies(selected.id);
      if (!row) {
        state.activeSpeciesEntry = null;
        renderList(page);
        return;
      }
      page.setAttribute('data-species-detail', selected.kind);
      if (selected.kind === 'creature') renderCreature(page, row);
      else renderSpecies(page, row);
    }

    function render() {
      const page = host();
      if (!page) return;
      const world = worldId();
      if (cache.world !== world) {
        resetForWorld(world);
        state.activeSpeciesEntry = null;
        returnTo = '';
      }
      if (!world) {
        page.replaceChildren(messagePage(t('Open a world to see its species and creatures.')));
        return;
      }
      if (!cache.creatures && !cache.error && !cache.pending) load();
      if (cache.error) {
        page.replaceChildren(messagePage(cache.error, { error: true, retry: true }));
        return;
      }
      if (!cache.creatures) {
        page.replaceChildren(messagePage(t('Reading the species and creatures…')));
        return;
      }
      const shell = el('article', 'lands-browser species-browser');
      const selected = entry();
      if (selected && !query()) renderEntry(shell, selected);
      else renderList(shell);
      page.replaceChildren(shell);
      if (returnTo) {
        const [kind, id] = returnTo.split(':');
        returnTo = '';
        page.querySelector?.(`[data-species-${kind}="${id}"]`)?.focus?.();
      }
    }

    function showList() {
      state.activeSpeciesEntry = null;
      render();
      const page = host();
      if (page && page.scrollTop !== undefined) page.scrollTop = 0;
    }

    function onClick(event) {
      const page = host();
      const find = selector => event.target?.closest?.(selector);
      if (!page?.contains?.(event.target)) return;
      if (find('[data-species-back]')) { showList(); return; }
      if (find('[data-species-retry]')) { load(); return; }
      const creature = find('[data-species-creature]');
      if (creature) {
        returnTo = `creature:${creature.getAttribute('data-species-creature')}`;
        state.activeSpeciesEntry = { kind: 'creature', id: creature.getAttribute('data-species-creature') };
        render();
        page.scrollTop = 0;
        return;
      }
      const species = find('[data-species-species]');
      if (species) {
        returnTo = `species:${species.getAttribute('data-species-species')}`;
        state.activeSpeciesEntry = { kind: 'species', id: species.getAttribute('data-species-species') };
        render();
        page.scrollTop = 0;
        return;
      }
      const editCreature = find('[data-species-edit-creature]');
      if (editCreature) { context.openCreature?.(editCreature.getAttribute('data-species-edit-creature')); return; }
      const newCreature = find('[data-species-new-creature]');
      if (newCreature) { context.newCreature?.(); return; }
      const editSpecies = find('[data-species-edit-species]');
      if (editSpecies) {
        const row = findSpecies(editSpecies.getAttribute('data-species-edit-species'));
        context.openSpecies?.(editSpecies.getAttribute('data-species-edit-species'), {
          authored: Boolean(row && authoredIds().has(row.id)),
        });
        return;
      }
      const fullPage = find('[data-species-page]');
      if (fullPage) { context.openGazetteer?.(`species:${fullPage.getAttribute('data-species-page')}`); return; }
      const map = find('[data-species-map]');
      if (map) { context.showOnMap?.(map.getAttribute('data-species-map')); return; }
      const lore = find('[data-species-lore]');
      if (lore) context.openLore?.(lore.getAttribute('data-species-lore'));
    }

    function onChanged() { forgot(); }

    function init() {
      if (initialized) return controller;
      initialized = true;
      host()?.addEventListener?.('click', onClick);
      doc.addEventListener?.('atlas:wildlife-saved', onChanged);
      doc.addEventListener?.('atlas:bestiary-saved', onChanged);
      return controller;
    }

    function dispose() {
      if (!initialized) return controller;
      host()?.removeEventListener?.('click', onClick);
      doc.removeEventListener?.('atlas:wildlife-saved', onChanged);
      doc.removeEventListener?.('atlas:bestiary-saved', onChanged);
      initialized = false;
    }

    // A draft has no calculated range yet. Render the written parts with the
    // actual article renderer, without map links or a nested Edit button.
    function previewCreature(target, draft) {
      target.replaceChildren();
      renderCreature(target, draft, true);
    }

    const controller = Object.freeze({ init, render, dispose, load, refresh: forgot, previewCreature });
    return controller;
  }

  return { create, KIND_ORDER, KIND_LABELS, LAIR_LABELS };
}));
