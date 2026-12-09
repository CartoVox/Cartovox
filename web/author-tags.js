/* Author-made tags: a name, a colour and a short explanation, put on any
   named thing of the world -- realms, cultures, faiths, species, places,
   characters, a lore page (a magic system or a pantheon among them) or a
   manuscript scene. The Tags page lists every tag and, for one tag, every
   thing that carries it; the same tag on a magic system and on a faith is
   what links the two.

   What each thing carries is kept by world/author_tags.py, except the
   author's lore, whose tags stay in the files they were written in and are
   read here as if they were author tags. This module is loaded lazily with
   the Tags page and the tag pickers on the Gazetteer, Your lore and a
   scene's panel (web/workspace-assets.js, group "tags"). */
(function attachAtlasAuthorTags(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasAuthorTags = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function authorTagsModule() {
  'use strict';
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const GROUP_LABELS = Object.freeze({
    magic_system: 'Magic systems', pantheon: 'Pantheons', religions: 'Faiths',
    cultures: 'Cultures', realms: 'Realms and peoples', species: 'Species',
    cities: 'Places', characters: 'Characters', lore: 'Your lore',
    scene: 'Scenes', places: 'Places', lands: 'Lands', waters: 'Waters',
  });
  const DECLARED_GROUPS = Object.freeze(['magic_system', 'pantheon', 'religions', 'cultures',
    'realms', 'species', 'cities', 'characters', 'lore', 'scene']);

  function esc(value) {
    return String(value ?? '').replace(/[&<>"']/g, ch => ({
      '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#039;',
    }[ch]));
  }

  function chip(tag, { selected = false, attribute = 'data-author-tag', label = null, displayOnly = false } = {}) {
    const colour = /^#[0-9a-fA-F]{6}$/.test(String(tag?.colour || '')) ? tag.colour : '#c8743a';
    const element = displayOnly ? 'span' : 'button';
    const buttonAttrs = displayOnly ? '' : `type="button" aria-pressed="${selected ? 'true' : 'false'}"`;
    return `<${element} ${buttonAttrs} class="ms-chip author-tag-chip${selected ? ' is-selected' : ''}" ${attribute}="${esc(tag?.id || tag?.name || '')}"
      title="${esc(tag?.explanation || '')}">
      <span class="author-tag-dot" style="background:${esc(colour)}" aria-hidden="true"></span>${esc(label ?? tag?.name ?? '')}
      ${tag?.count ? `<small>${esc(String(tag.count))}</small>` : ''}</${element}>`;
  }

  function groupLabel(item) {
    const kind = String(item?.kind || '');
    const label = String(item?.kind_label || '');
    if (kind === 'lore' && ['Magic system', 'Pantheon', 'Faction org chart'].includes(label)) {
      return label === 'Magic system' ? t('Magic systems') : label === 'Pantheon' ? t('Pantheons') : t('Factions');
    }
    return GROUP_LABELS[kind] ? t(GROUP_LABELS[kind]) : t(label || 'Other');
  }

  /* One picker for any surface: the tags already on the thing, and a list
     of the rest. It only reports the chosen names; the caller saves them the
     way its own surface saves (a lore page in its note, a place in the tag
     store). Creating a tag lives on the Tags page, so the picker links there. */
  function picker(doc, { tags = [], selected = [], onChange = null, onOpenTags = null, disabled = false } = {}) {
    const box = doc.createElement('div');
    box.className = 'author-tag-picker';
    const chips = doc.createElement('div');
    chips.className = 'ms-chips author-tag-chips';
    chips.setAttribute('role', 'group');
    chips.setAttribute('aria-label', t('Tags on this'));
    const byName = new Map(tags.map(tag => [String(tag.name).toLowerCase(), tag]));
    const chosen = [];
    for (const name of selected || []) {
      const text = String(name || '').trim();
      if (text && !chosen.some(row => row.toLowerCase() === text.toLowerCase())) chosen.push(text);
    }
    const add = doc.createElement('select');
    add.className = 'author-tag-add';
    add.dataset.tip = "Apply the selected tag to this item.";
    add.setAttribute('aria-label', t('Add a tag'));
    add.disabled = Boolean(disabled);
    const manage = doc.createElement('button');
    manage.type = 'button';
    manage.className = 'btn btn-ghost btn-sm';
    manage.textContent = t('All tags');
    manage.dataset.authorTagAll = '';
    manage.disabled = Boolean(disabled);
    if (onOpenTags) manage.addEventListener('click', () => onOpenTags());

    function paint() {
      chips.replaceChildren();
      for (const name of chosen) {
        const row = byName.get(name.toLowerCase()) || { id: name, name, colour: '#c8743a' };
        const wrap = doc.createElement('span');
        wrap.className = 'author-tag-choice';
        wrap.innerHTML = chip(row, { selected: true, attribute: 'data-selected-tag', displayOnly: true });
        const remove = doc.createElement('button');
        remove.type = 'button';
        remove.className = 'author-tag-remove';
        remove.setAttribute('aria-label', t('Take {name} off', { name }));
        remove.textContent = '×';
        remove.disabled = Boolean(disabled);
        remove.dataset.tip = "Remove this tag from the item while keeping it in the world\u2019s list.";
        remove.addEventListener('click', () => {
          const at = chosen.findIndex(item => item.toLowerCase() === name.toLowerCase());
          if (at >= 0) chosen.splice(at, 1);
          paint();
          onChange?.([...chosen]);
        });
        wrap.append(remove);
        chips.append(wrap);
      }
      add.replaceChildren();
      const empty = doc.createElement('option');
      empty.value = '';
      empty.textContent = chosen.length ? t('Add another tag…') : t('Add a tag…');
      add.append(empty);
      for (const tag of [...tags].sort((a, b) => a.name.localeCompare(b.name))) {
        if (chosen.some(name => name.toLowerCase() === String(tag.name).toLowerCase())) continue;
        const option = doc.createElement('option');
        option.value = tag.name;
        option.textContent = tag.name;
        add.append(option);
      }
    }

    add.addEventListener('change', () => {
      const name = add.value;
      if (!name) return;
      chosen.push(name);
      paint();
      onChange?.([...chosen]);
    });
    paint();
    box.append(chips, add, manage);
    return { element: box, values: () => [...chosen] };
  }

  function create(context = {}) {
    const doc = context.document || {};
    const state = context.state || {};
    const host = context.host || (() => null);
    const request = context.fetch;
    const escapeHtml = context.escapeHtml || esc;
    const announce = context.announce || (() => {});
    const confirmAsk = context.confirm || (async () => true);
    let cache = { world: null, revision: null, tags: [], pending: null };
    let loading = false;
    let error = '';
    let message = '';
    let query = '';
    let activeId = '';
    let editing = null;
    let shownWorld = null;

    function activeWorld() {
      return String(state.activeWorldId || '');
    }

    function enterWorld() {
      const world = activeWorld();
      if (shownWorld !== world) {
        shownWorld = world;
        activeId = ''; query = ''; editing = null; error = ''; message = '';
      }
    }

    function cached() {
      return cache.world === activeWorld() ? cache : null;
    }

    function apply(answer) {
      cache = { world: activeWorld(), activeRingId: answer?.active_ring_id, revision: Number(answer?.revision) || 0,
        tags: Array.isArray(answer?.tags) ? answer.tags : [], pending: null };
      return cache;
    }

    async function load({ force = false } = {}) {
      const world = activeWorld();
      if (!world) { cache = { world: null, revision: null, tags: [], pending: null }; return cache; }
      if (!force && cache.world === world && cache.revision !== null) return cache;
      if (!force && cache.pending && cache.world === world) return cache.pending;
      const ticket = { world, revision: null, tags: [], pending: null };
      cache = ticket;
      const pending = Promise.resolve(request(`/api/worlds/${encodeURIComponent(world)}/tags`))
        .then(response => (response.ok ? response.json() : Promise.reject(new Error(
          t('The tags could not be read.')))))
        .then(answer => {
          if (state.activeWorldId !== world || cache !== ticket) return cache;
          return apply(answer);
        })
        .catch(cause => {
          if (state.activeWorldId === world) error = cause.message || t('The tags could not be read.');
          throw cause;
        });
      ticket.pending = pending;
      cache = ticket;
      try { return await pending; }
      finally { if (cache === ticket) cache = { ...ticket, pending: null }; }
    }

    async function save(body, done) {
      const world = activeWorld();
      const held = await load();
      if (!world || activeWorld() !== world) return null;
      const response = await request(`/api/worlds/${encodeURIComponent(world)}/tags`, {
        method: 'PATCH', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...body, revision: held?.revision ?? 0 }),
      });
      const answer = await response.json().catch(() => ({}));
      if (!response.ok) {
        if (response.status === 409) await load({ force: true });
        throw new Error(answer.error || t('The tag change could not be saved.'));
      }
      if (activeWorld() !== world) return answer;
      await load({ force: true });
      if (activeWorld() !== world) return answer;
      message = done || t('Tags saved.');
      announce('completed', message, '');
      // The Gazetteer index and the web of relations hold their own copy of
      // what each name carries; a tag edit asks them to read it again.
      try {
        doc.dispatchEvent?.(new globalThis.CustomEvent('cartovox:tags-saved', {
          detail: { worldId: world } }));
      } catch (_) { /* an environment without CustomEvent keeps its own copy */ }
      render();
      return answer;
    }

    async function assign(target, tagIds) {
      const answer = await save({ action: 'assign', target, tags: tagIds },
        t('Tags saved.'));
      return answer;
    }

    function openTag(id) {
      enterWorld();
      activeId = String(id || '');
      editing = null;
      query = '';
      context.openView?.('tags');
      render();
    }

    function newTag() {
      enterWorld();
      activeId = '';
      editing = { name: '', colour: '#c8743a', explanation: '' };
      error = '';
      message = '';
      render();
    }

    function openTags() {
      enterWorld();
      activeId = '';
      editing = null;
      query = '';
      context.openView?.('tags');
      render();
    }

    function filtered(tags) {
      const needle = query.trim().toLowerCase();
      if (!needle) return tags;
      return tags.filter(tag => [tag.name, tag.explanation,
        ...(tag.uses || []).map(item => item.name)].join(' ').toLowerCase().includes(needle));
    }

    function tagCard(tag) {
      return `<article class="author-tag-card" data-author-tag-card="${escapeHtml(tag.id)}">
        <button type="button" class="author-tag-open" data-author-tag-open="${escapeHtml(tag.id)}">
          <span class="author-tag-dot" style="background:${escapeHtml(tag.colour)}" aria-hidden="true"></span>
          <strong>${escapeHtml(tag.name)}</strong>
          <small>${escapeHtml(tag.count === 1 ? t('1 thing') : t('{count} things', { count: tag.count }))}</small>
        </button>
        ${tag.explanation ? `<p class="author-tag-explanation">${escapeHtml(tag.explanation)}</p>` : ''}
        <div class="btn-row author-tag-actions">
          <button type="button" class="btn btn-ghost btn-sm" data-author-tag-edit="${escapeHtml(tag.id)}">${escapeHtml(t('Edit tag'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-author-tag-delete="${escapeHtml(tag.id)}">${escapeHtml(t('Delete tag'))}</button>
        </div>
      </article>`;
    }

    function formHtml() {
      const row = editing || { name: '', colour: '#c8743a', explanation: '' };
      const editingTag = Boolean(row.id);
      return `<form class="author-tag-form" id="author-tag-form">
        <h3>${escapeHtml(editingTag ? t('Edit tag') : t('New tag'))}</h3>
        <label>${escapeHtml(t('Name'))}
          <input id="author-tag-name" type="text" maxlength="60" value="${escapeHtml(row.name)}"
            autocomplete="off" ${editingTag ? 'readonly' : ''} required></label>
        <label>${escapeHtml(t('Colour'))}
          <input id="author-tag-colour" type="color" value="${escapeHtml(row.colour || '#c8743a')}"></label>
        <label>${escapeHtml(t('What it means'))}
          <textarea id="author-tag-explanation" rows="2" maxlength="280"
            placeholder="${escapeHtml(t('One line an author would say: who or what this marks'))}">${escapeHtml(row.explanation || '')}</textarea></label>
        <div class="btn-row">
          <button type="submit" data-tip="Save the name, colour and meaning in this world’s tags." class="btn btn-primary btn-sm">${escapeHtml(editingTag ? t('Save tag') : t('Create tag'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" id="author-tag-cancel">${escapeHtml(t('Cancel'))}</button>
        </div>
      </form>`;
    }

    function detailHtml(tag) {
      const groups = [];
      for (const item of tag.uses || []) {
        const label = groupLabel(item);
        let group = groups.find(row => row.label === label);
        if (!group) groups.push(group = { label, rows: [] });
        group.rows.push(item);
      }
      const itemHtml = item => {
        const open = item.open || {};
        if (open.type === 'chapter') {
          return `<button type="button" class="ms-chip author-tag-open-item" data-author-tag-scene="${escapeHtml(
            JSON.stringify({ book: open.book || '', chapter: open.chapter || '', scene: open.scene || '', ring_id: open.ring_id }))}">${escapeHtml(item.name || '')}</button>`;
        }
        return `<button type="button" class="ms-chip author-tag-open-item" data-author-tag-gazetteer="${escapeHtml(item.id || '')}">${escapeHtml(item.name || '')}</button>`;
      };
      return `<section class="author-tag-detail" aria-label="${escapeHtml(t('Tag {name}', { name: tag.name }))}">
        <button type="button" class="btn btn-ghost btn-sm" data-author-tag-all>${escapeHtml(t('All tags'))}</button>
        <header class="author-tag-detail-head">
          <span class="author-tag-dot" style="background:${escapeHtml(tag.colour)}" aria-hidden="true"></span>
          <h3>${escapeHtml(tag.name)}</h3>
          <small>${escapeHtml(tag.count === 1 ? t('1 thing') : t('{count} things', { count: tag.count }))}</small>
        </header>
        ${tag.explanation ? `<p class="author-tag-explanation">${escapeHtml(tag.explanation)}</p>` : ''}
        <div class="btn-row author-tag-actions">
          <button type="button" class="btn btn-ghost btn-sm" data-author-tag-edit="${escapeHtml(tag.id)}">${escapeHtml(t('Edit tag'))}</button>
          <button type="button" class="btn btn-ghost btn-sm" data-author-tag-delete="${escapeHtml(tag.id)}">${escapeHtml(t('Delete tag'))}</button>
        </div>
        ${groups.length ? groups.map(group => `<div class="author-tag-group">
          <h4>${escapeHtml(group.label)}</h4>
          <div class="ms-chips">${group.rows.map(itemHtml).join('')}</div>
        </div>`).join('') : `<p class="side-note" data-keep-note>${escapeHtml(t('Nothing carries this tag yet. Put it on a place, a culture, a faith, a magic system or a scene.'))}</p>`}
      </section>`;
    }

    function render() {
      if (state.activeCodexView && state.activeCodexView !== 'tags') return;
      enterWorld();
      const target = host();
      if (!target) return;
      const world = activeWorld();
      if (!world) {
        target.innerHTML = `<div class="empty-state"><p>${escapeHtml(t('Open a world to make its tags.'))}</p></div>`;
        return;
      }
      if (loading) {
        target.innerHTML = `<p class="side-note" role="status">${escapeHtml(t('Reading the tags…'))}</p>`;
        return;
      }
      if (!cached() || cache.pending) {
        target.innerHTML = `<p class="side-note" role="status">${escapeHtml(t('Reading the tags…'))}</p>`;
        loading = true;
        load().catch(() => {}).finally(() => { loading = false; render(); });
        return;
      }
      const tags = cached().tags;
      let active = activeId ? tags.find(tag => tag.id === activeId) : null;
      if (activeId && !active) activeId = '';
      function resultsHtml() {
        if (active) return detailHtml(active);
        const shown = filtered(tags);
        return shown.length ? `<div class="author-tag-list">${shown.map(tagCard).join('')}</div>`
          : `<div class="empty-state"><p>${escapeHtml(query ? t('No tags match that search.') : t('No tags yet. Make the first one to mark what matters in this world.'))}</p></div>`;
      }
      target.innerHTML = `<section class="author-tags-view" aria-labelledby="author-tags-title">
        <header class="author-tags-head">
          <h2 id="author-tags-title">${escapeHtml(t('Tags'))}</h2>
          <p class="side-note">${escapeHtml(t('Tags are yours: name one, give it a colour and a short explanation, then put it on any named thing. Search, the Gazetteer and the web of relations show them, and a tag shared by a magic system and a faith links the two.'))}</p>
        </header>
        ${message ? `<p class="ms-note author-tag-status" role="status">${escapeHtml(message)}</p>` : ''}
        ${error ? `<p class="ms-note is-error" role="status">${escapeHtml(error)}</p>` : ''}
        ${editing ? formHtml() : `<div class="author-tags-tools">
          <input id="author-tags-search" type="search" value="${escapeHtml(query)}"
            placeholder="${escapeHtml(t('Find a tag'))}" aria-label="${escapeHtml(t('Find a tag'))}" autocomplete="off">
          <button type="button" class="btn btn-primary btn-sm" id="author-tag-new">${escapeHtml(t('New tag'))}</button>
        </div>`}
        ${editing ? '' : `<div class="author-tag-results">${resultsHtml()}</div>`}
      </section>`;

      if (editing) {
        const form = target.querySelector('#author-tag-form');
        form.addEventListener('input', () => {
          editing.name = form.querySelector('#author-tag-name').value;
          editing.colour = form.querySelector('#author-tag-colour').value;
          editing.explanation = form.querySelector('#author-tag-explanation').value;
        });
        form.addEventListener('submit', event => {
          event.preventDefault();
          const name = String(target.querySelector('#author-tag-name')?.value || '').trim();
          const colour = String(target.querySelector('#author-tag-colour')?.value || '');
          const explanation = String(target.querySelector('#author-tag-explanation')?.value || '');
          if (!name) { error = t('Give the tag a name first.'); render(); return; }
          const body = editing.id
            ? { action: 'edit', id: editing.id, colour, explanation }
            : { action: 'create', name, colour, explanation };
          const draft = editing;
          save(body, editing.id ? t('Tag saved.') : t('Tag made.')).then(() => {
            if (activeWorld() === world && editing === draft) { editing = null; error = ''; render(); }
          }).catch(cause => {
            if (activeWorld() === world && editing === draft) { error = cause.message; render(); }
          });
        });
        target.querySelector('#author-tag-cancel')?.addEventListener('click', () => { editing = null; error = ''; render(); });
        target.querySelector(editing.id ? '#author-tag-explanation' : '#author-tag-name')?.focus?.();
        return;
      }
      target.querySelector('#author-tag-new')?.addEventListener('click', newTag);
      target.querySelector('#author-tags-search')?.addEventListener('input', event => {
        query = String(event.target.value || '');
        activeId = '';
        active = null;
        target.querySelector('.author-tag-results').innerHTML = resultsHtml();
        bindResults();
      });
      bindResults();

      function bindResults() {
        target.querySelectorAll('[data-author-tag-open]').forEach(button => button.addEventListener('click', () => openTag(button.dataset.authorTagOpen)));
        target.querySelectorAll('[data-author-tag-all]').forEach(button => button.addEventListener('click', openTags));
        target.querySelectorAll('[data-author-tag-edit]').forEach(button => button.addEventListener('click', () => {
          const tag = tags.find(row => row.id === button.dataset.authorTagEdit);
          if (!tag) return;
          editing = { id: tag.id, name: tag.name, colour: tag.colour, explanation: tag.explanation };
          render();
        }));
        target.querySelectorAll('[data-author-tag-delete]').forEach(button => button.addEventListener('click', async () => {
          const tag = tags.find(row => row.id === button.dataset.authorTagDelete);
          if (!tag) return;
          if (!await confirmAsk({ title: t('Delete tag {name}?', { name: tag.name }),
            description: t('A tag can be deleted only when nothing carries it.'),
            confirmLabel: t('Delete tag') })) return;
          save({ action: 'delete', id: tag.id }, t('Tag deleted.')).then(() => {
            if (activeId === tag.id) activeId = '';
            error = ''; render();
          }).catch(cause => { error = cause.message; render(); });
        }));
        target.querySelectorAll('[data-author-tag-gazetteer]').forEach(button => button.addEventListener('click', () => {
          context.openGazetteer?.(button.dataset.authorTagGazetteer);
        }));
        target.querySelectorAll('[data-author-tag-scene]').forEach(button => button.addEventListener('click', () => {
          try { context.openScene?.(JSON.parse(button.dataset.authorTagScene || '{}')); }
          catch (_) { /* a malformed row opens nothing */ }
        }));
      }
    }

    return Object.freeze({
      load, assign, openTag, openTags, newTag, render, invalidate: () => { cache = { world: null, revision: null, tags: [], pending: null }; },
      cached, current: () => cached()?.tags || [], revision: () => cached()?.revision ?? null,
    });
  }

  return { create, picker, chip, groupLabel, DECLARED_GROUPS };
}));
