/* CartoVox Compendium renaming: rename a thing where you read about it.

   The Compendium pages are generated from the lore and the name registry, and
   every realm, capital, culture, faith, place of power, range, river, lake,
   sea, desert, continent, ocean and natural region has one durable rename
   path: the lore editor's override file. This module puts that path beside
   each heading, so an author reading about the Province of Shirokoku can
   rename it there rather than hunting for the right dropdown. It builds an
   index of every renameable name from the open world, decorates a rendered
   Compendium page with a chip per matching heading, and turns the chip into the
   same in-place form the Lands pages use. */
(function attachAtlasCodexRename(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCodexRename = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function codexRenameModule() {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const GEOGRAPHIC_BUCKETS = Object.freeze({
    continents: 'continents', oceans: 'oceans', waters: 'waters', ranges: 'ranges',
    rivers: 'rivers', lakes: 'lakes', deserts: 'deserts', peaks: 'peaks',
  });

  function normalise(text) {
    return String(text || '').replace(/\s+/g, ' ').trim().toLowerCase();
  }

  /* Every renameable name in the open world, keyed by its lowercase text.
     Later entries never overwrite earlier ones, so a realm named like a
     river keeps the realm's rename path: the lore's own order of importance. */
  function buildIndex(world, regions = []) {
    const index = new Map();
    const add = (name, bucket, target, kind) => {
      const key = normalise(name);
      if (!key || index.has(key)) return;
      index.set(key, { name: String(name), bucket, target: String(target), kind });
    };
    const lore = world?.lore || {};
    const names = world?.summary?.names || {};
    (lore.realms || []).forEach(realm => add(realm.name, 'realms', realm.id || realm.name, 'realm'));
    Object.entries(names.cities || {}).forEach(([key, name]) =>
      add(name, 'cities', key, key.startsWith('C') ? 'capital' : 'settlement'));
    (lore.realms || []).forEach((realm, position) =>
      add(realm.capital, 'cities', `C${position + 1}`, 'capital'));
    (lore.cultures || []).forEach(culture => add(culture.name, 'cultures', culture.id || culture.name, 'culture'));
    (lore.religions || []).forEach(faith => add(faith.name, 'religions', faith.id || faith.name, 'religion'));
    (lore.places_of_power || []).forEach((place, position) =>
      add(place.name, 'powers', place.id || `P${position + 1}`, 'place of power'));
    Object.entries(GEOGRAPHIC_BUCKETS).forEach(([source, bucket]) => {
      Object.entries(names[source] || {}).forEach(([key, name]) =>
        add(name, bucket, key, source.replace(/s$/, '')));
    });
    (Array.isArray(regions) ? regions : []).forEach(region =>
      add(region.name, 'regions', region.id, 'natural region'));
    return index;
  }

  function create(context = {}) {
    const doc = context.document || {};
    const state = context.state || {};
    const renameEntity = context.renameEntity || null;
    const ownedListeners = [];
    let initialized = false;

    function listen(target, type, handler, options) {
      if (!target || typeof target.addEventListener !== 'function') return;
      target.addEventListener(type, handler, options);
      ownedListeners.push({ target, type, handler, options });
    }

    function index() {
      return buildIndex(state.activeWorldData, state.landGazetteer?.report?.regions || []);
    }

    /* The heading's own words, or the wiki link inside it, without the buttons
       set beside it (a say-aloud speaker, a saved marker). */
    function headingText(heading) {
      const link = heading.querySelector?.('[data-wikilink]');
      if (link) return link.getAttribute('data-wikilink');
      return [...(heading.childNodes || [])]
        .filter(node => !(node.tagName === 'BUTTON' || node.classList?.contains?.('codex-provenance')))
        .map(node => node.textContent).join('');
    }

    function decorate(host) {
      if (!host || !renameEntity || !state.activeWorldId) return 0;
      const entities = index();
      if (!entities.size) return 0;
      let count = 0;
      host.querySelectorAll('h1, h2, h3').forEach(heading => {
        if (heading.querySelector?.('[data-codex-rename]')) return;
        const entity = entities.get(normalise(headingText(heading)));
        if (!entity) return;
        const chip = doc.createElement('button');
        chip.type = 'button';
        chip.className = 'land-rename-button codex-rename-button';
        chip.textContent = t('Rename');
        chip.setAttribute('data-codex-rename', entity.bucket);
        chip.setAttribute('data-codex-target', entity.target);
        chip.setAttribute('data-codex-name', entity.name);
        chip.setAttribute('aria-label', t('Rename the {kind} {name}', { kind: t(entity.kind), name: entity.name }));
        chip.setAttribute('data-tip', t('The new name survives regeneration'));
        heading.append(chip);
        count += 1;
      });
      return count;
    }

    function openForm(chip) {
      const heading = chip.parentElement;
      if (!heading || heading.querySelector('.land-rename-form')) return;
      const form = doc.createElement('div');
      form.className = 'land-rename-form codex-rename-form';
      form.setAttribute('role', 'group');
      form.setAttribute('aria-label', t('Rename {name}', { name: chip.getAttribute('data-codex-name') || t('this entry') }));
      const input = doc.createElement('input');
      input.type = 'text';
      input.value = chip.getAttribute('data-codex-name') || '';
      input.maxLength = 80;
      input.setAttribute('aria-label', t('New name'));
      const save = doc.createElement('button');
      save.type = 'button';
      save.className = 'btn btn-primary btn-sm';
      save.textContent = t('Save');
      save.setAttribute('data-codex-rename-save', 'true');
      const cancel = doc.createElement('button');
      cancel.type = 'button';
      cancel.className = 'btn btn-ghost btn-sm';
      cancel.textContent = t('Cancel');
      cancel.setAttribute('data-codex-rename-cancel', 'true');
      const status = doc.createElement('span');
      status.className = 'land-rename-status';
      status.setAttribute('role', 'status');
      form.append(input, save, cancel, status);
      globalThis.CartovoxRecords?.preview(form, state, input);
      const id = context.suggestionEntity?.({bucket: chip.getAttribute('data-codex-rename'),
        target: chip.getAttribute('data-codex-target'), name: input.value});
      if (id && context.suggestNames) {
        const suggest = doc.createElement('button');
        suggest.type = 'button';
        suggest.className = 'btn btn-ghost btn-sm';
        suggest.textContent = t('Suggest names');
        suggest.addEventListener('click', () => context.suggestNames(id, candidate => {
          if (!form.isConnected || form.dataset.saving === 'true') return;
          input.value = candidate.name;
          form.nameSuggestion = {entityId: typeof id === 'string' ? id : null, ...candidate};
          status.textContent = candidate.meaning ? t('Means: {meaning}. Save to keep it.', { meaning: candidate.meaning }) : t('Save to keep it.');
          input.focus?.();
        }));
        form.append(suggest);
      }
      input.addEventListener('keydown', event => {
        if (event.key === 'Enter') { event.preventDefault(); submit(form); }
        if (event.key === 'Escape') { event.preventDefault(); close(form); }
      });
      chip.hidden = true;
      heading.after(form);
      input.focus?.();
      input.select?.();
    }

    function close(form) {
      const heading = form?.previousElementSibling;
      form?.remove?.();
      heading?.querySelectorAll?.('[data-codex-rename]').forEach(chip => { chip.hidden = false; });
    }

    async function submit(form) {
      const heading = form?.previousElementSibling;
      const chip = heading?.querySelector?.('[data-codex-rename]');
      const input = form?.querySelector('input');
      const status = form?.querySelector('.land-rename-status');
      const name = String(input?.value || '').trim();
      if (!chip || !name || !renameEntity || form.dataset.saving === 'true') return;
      if (name === chip.getAttribute('data-codex-name')) { close(form); return; }
      form.dataset.saving = 'true';
      form.querySelectorAll('input, button').forEach(node => { node.disabled = true; });
      if (status) status.textContent = t('Saving…');
      let saved = false;
      try {
        saved = await renameEntity(
          chip.getAttribute('data-codex-rename'), chip.getAttribute('data-codex-target'), name,
          chip.getAttribute('data-codex-name'), form.nameSuggestion?.name === name ? form.nameSuggestion : null);
      } catch (_error) {
        saved = false;
      }
      if (saved) {
        globalThis.CartovoxRecords?.renamed(state, chip.getAttribute('data-codex-name'), name);
        return;
      }
      form.dataset.saving = 'false';
      form.querySelectorAll('input, button').forEach(node => { node.disabled = false; });
      if (status) status.textContent = t('The name could not be saved. The world is unchanged.');
    }

    function init(host) {
      if (initialized) return controller;
      initialized = true;
      listen(host, 'click', event => {
        const chip = event.target?.closest?.('[data-codex-rename]');
        if (chip && host.contains?.(chip)) { event.preventDefault(); openForm(chip); return; }
        const save = event.target?.closest?.('[data-codex-rename-save]');
        if (save && host.contains?.(save)) { event.preventDefault(); submit(save.closest('.codex-rename-form')); return; }
        const cancel = event.target?.closest?.('[data-codex-rename-cancel]');
        if (cancel && host.contains?.(cancel)) { event.preventDefault(); close(cancel.closest('.codex-rename-form')); }
      });
      return controller;
    }

    function dispose() {
      while (ownedListeners.length) {
        const listener = ownedListeners.pop();
        listener.target.removeEventListener?.(listener.type, listener.handler, listener.options);
      }
      initialized = false;
    }

    const controller = Object.freeze({ init, dispose, decorate, index });
    return controller;
  }

  return { create, buildIndex, normalise };
}));
