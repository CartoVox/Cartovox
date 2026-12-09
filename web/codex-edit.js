/* CartoVox Compendium editing: change generated lore where you read it.

   Every realm, culture, faith question, place of power and era the forge
   wrote has had a durable edit path for a while -- the per-entry override
   buckets "Describe everything" writes, which survive regeneration -- but a
   tester reading the Realms page found no way to reach it: "I can't find an
   option to, say, change the generated lore." The page only offered Rename.

   So each heading that names one of those entries gets an Edit button beside
   its Rename chip, opening that entry alone in the describe sheet with a way
   straight back, and a marker saying whose words the section holds: Written
   by you, Partly yours, or Generated. Each page also gets its own actions:
   a story hook, lore for the whole world. History has its own editor
   (web/compendium-history.js). */
(function attachAtlasCodexEdit(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasCodexEdit = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function codexEditModule() {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  /* The Compendium page, and the describe sheet's kind for the entries it heads. */
  const VIEW_BUCKETS = Object.freeze({
    cultures: 'cultures', religions: 'religions',
    places_of_power: 'places_of_power', timeline: 'eras',
  });
  const VIEW_LABELS = Object.freeze({
    overview: 'the Overview', cultures: 'Cultures', religions: 'Religions',
    places_of_power: 'Places of power', timeline: 'History', trade: 'Trade', story_hooks: 'Story hooks',
    notes: 'Your canon', gazetteer: 'the Gazetteer',
  });
  /* The words are the shared provenance vocabulary (shared-helpers.js), so
     a page says of an entry exactly what the Gazetteer and the Manuscript's
     world reference say of a fact. */
  const Words = (typeof module !== 'undefined' && module.exports
    ? require('./shared-helpers.js') : globalThis.AtlasHelpers).PROVENANCE;
  const PROVENANCE = Object.freeze({
    author: Words.canon,
    mixed: `${Words.suggested}, partly ${Words.canon.toLowerCase()}`,
    generated: Words.suggested,
    blank: 'Yours to write',
  });

  /* A quote that asks the author something opens with one of these
     (web/codex-content.js authorPrompt), in the reader's language or, on a
     page drawn before the catalogue loaded, in English. */
  const DECIDES = Object.freeze(['Author prompt:', 'Author decision', 'Author decision · awaiting acceptance:']);
  function asks(node, openings) {
    const text = normalise(node?.textContent);
    return openings.flatMap(key => [key, t(key)])
      .some(word => text.startsWith(normalise(word).replace(/:$/, '')));
  }

  function normalise(text) {
    return String(text || '').replace(/\s+/g, ' ').trim().toLowerCase();
  }

  function valueAt(entry, key) {
    let at = entry;
    for (const step of String(key || '').split('.')) {
      if (at === null || typeof at !== 'object') return '';
      at = at[step];
    }
    return at === null || at === undefined ? '' : String(at);
  }

  function statusAt(entry, key) {
    const path = String(key || '').split('.');
    const leaf = path.pop();
    let at = entry;
    for (const step of path) {
      if (at === null || typeof at !== 'object') return '';
      at = at[step];
    }
    return String(at?.field_status?.[leaf] || '');
  }

  /** Whose words an entry's prose is: every written field the author's,
      some of them, none, or nothing written at all yet. `fields` are the
      describe sheet's fields for the entry's kind. */
  function provenance(entry, fields) {
    let author = 0;
    let other = 0;
    for (const field of fields || []) {
      if (!valueAt(entry, field.key).trim()) continue;
      const status = statusAt(entry, field.key);
      if (status === 'author' || status === 'author_intent' || status === 'author_canon') author += 1;
      else other += 1;
    }
    if (author && !other) return 'author';
    if (author) return 'mixed';
    return other ? 'generated' : 'blank';
  }

  /** The entries a Compendium page's headings may name, by lowercase name. */
  function entriesFor(view, lore, rowsFor) {
    const bucket = VIEW_BUCKETS[view];
    const index = new Map();
    if (!bucket || typeof rowsFor !== 'function') return index;
    for (const entry of rowsFor(lore, bucket) || []) {
      const id = String(entry?.id || entry?.name || '');
      const name = normalise(entry?.name);
      if (id && name && !index.has(name)) index.set(name, { bucket, id, name: String(entry.name), entry });
    }
    return index;
  }

  /* A page's own actions, above its first heading. */
  const PAGE_ACTIONS = Object.freeze({
    // The world-scope writing action lives in the Overview's own lore section.
    overview: [['open-lore', 'Your lore', 'Browse the lore you have written for this world, grouped by category.']],
    notes: [['lore-new', 'Write a new entry', 'Open a blank entry to write more lore for this world.'], ['open-lore', 'Your lore, by category', 'Browse the lore you have written for this world, grouped by category.']],
    cultures: [['describe-all', 'Describe every culture', 'Open the editor for the descriptions of all entries on this page.']],
    religions: [['describe-all', 'Describe every faith', 'Open the editor for the descriptions of all entries on this page.']],
    places_of_power: [['describe-all', 'Describe every place of power', 'Open the editor for the descriptions of all entries on this page.']],
    story_hooks: [['add-hook', 'Add a story hook', 'Open the story hook form to write a new lead for your world.']],
    trade: [['edit-trade', 'Edit currency lore', 'Open the editor for the world’s currencies and their lore.'], ['trade-routes', 'Trade routes', 'Show the trade routes connecting places in this world.']],
  });

  function create(context = {}) {
    const doc = context.document || {};
    const state = context.state || {};
    const describe = context.describe || {};
    const ownedListeners = [];
    let initialized = false;

    function listen(target, type, handler) {
      if (!target?.addEventListener) return;
      target.addEventListener(type, handler);
      ownedListeners.push({ target, type, handler });
    }

    /* The heading's own words: its wiki link, or its text without the
       chips already set beside it. */
    function headingText(heading) {
      const link = heading.querySelector?.('[data-wikilink]');
      if (link) return link.getAttribute('data-wikilink');
      return [...(heading.childNodes || [])]
        .filter(node => !(node.tagName === 'BUTTON' || node.classList?.contains?.('codex-provenance')))
        .map(node => node.textContent).join('');
    }

    function button(text, attrs) {
      const node = doc.createElement('button');
      node.type = 'button';
      node.textContent = text;
      for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
      return node;
    }

    /** Decorate a rendered Compendium page, after the rename chips: Edit goes in
        front of Rename and the marker after both. Returns the entries found. */
    function decorate(host, view = state.activeCodexView) {
      if (!host || !state.activeWorldId) return 0;
      const lore = state.activeWorldData?.lore || null;
      const entries = entriesFor(view, lore, describe.rowsFor);
      const actions = view === 'religions'
        ? (entries.size ? (entries.size > 1 ? PAGE_ACTIONS.religions : null) : [['add-faith', 'Add a faith', 'Open the lore editor to add a faith to this world.']])
        : PAGE_ACTIONS[view];
      if (actions && !state.codexSearchQuery && !host.querySelector?.('[data-codex-page-actions]')) {
        const bar = doc.createElement('div');
        bar.className = 'codex-page-actions';
        bar.setAttribute('data-codex-page-actions', view);
        bar.setAttribute('role', 'group');
        bar.setAttribute('aria-label', t('Change this page'));
        for (const [action, label, tip] of actions) {
          bar.append(button(t(label), { class: 'btn btn-ghost btn-sm', 'data-codex-page-action': action,
            ...(tip ? { 'data-tip': t(tip) } : {}) }));
        }
        const title = host.querySelector?.('h1');
        if (title) title.after(bar); else host.prepend?.(bar);
      }
      if (!entries.size) return 0;
      const fields = describe.FIELDS?.[VIEW_BUCKETS[view]] || [];
      let count = 0;
      host.querySelectorAll('h2').forEach(heading => {
        if (heading.querySelector?.('[data-codex-edit]')) return;
        const found = entries.get(normalise(headingText(heading)));
        if (!found) return;
        const mark = provenance(found.entry, fields);
        const badge = doc.createElement('span');
        badge.className = 'codex-provenance';
        badge.setAttribute('data-provenance', mark);
        badge.textContent = t(PROVENANCE[mark]);
        const faithQuestion = view === 'religions' && found.entry.author_question
          && mark !== 'author' && mark !== 'mixed';
        const edit = button(faithQuestion ? t('Answer faith question') : t('Edit'), {
          class: 'land-rename-button codex-edit-button',
          'data-codex-edit': found.bucket, 'data-codex-edit-id': found.id,
          'aria-label': faithQuestion ? t('Answer the question for {name}', { name: found.name })
            : t('Edit {name}', { name: found.name }),
          'data-tip': t('Your words survive regeneration'),
        });
        const rename = heading.querySelector?.('[data-codex-rename]');
        if (rename) heading.insertBefore(edit, rename); else heading.append(edit);
        if (view === 'places_of_power' && Number.isFinite(found.entry.lat) && Number.isFinite(found.entry.lon)) {
          heading.append(button(t('Show on map'), { class: 'land-rename-button codex-edit-button',
            'data-codex-power-map': found.id }));
        }
        heading.append(badge);
        // Faiths have one editor per entry.
        if (view !== 'religions') {
          for (let node = heading.nextElementSibling; node && node.tagName !== 'H2'; node = node.nextElementSibling) {
            if (node.tagName !== 'BLOCKQUOTE' || node.querySelector?.('[data-codex-edit]')) continue;
            if (!asks(node, DECIDES)) continue;
            const answer = button(t('Write it'), {
              class: 'btn btn-ghost btn-sm codex-answer-button', 'data-codex-edit': found.bucket,
              'data-codex-edit-id': found.id, 'aria-label': t('Write the answer for {name}', { name: found.name }),
            });
            (node.lastElementChild || node).append(doc.createTextNode(' '), answer);
          }
        }
        count += 1;
      });
      return count;
    }

    function from(view) {
      return { view, label: t(VIEW_LABELS[view] || 'the page') };
    }

    function onClick(event) {
      const map = event.target?.closest?.('[data-codex-power-map]');
      if (map) {
        const id = map.getAttribute('data-codex-power-map');
        const entry = (state.activeWorldData?.lore?.places_of_power || []).find(row => row.id === id);
        if (entry) context.showPower?.(entry);
        return;
      }
      const priceInput = event.target?.closest?.('[data-ui-action="open-market-price-input"]');
      if (priceInput) {
        event.stopPropagation();
        context.openMarketPriceInput?.(priceInput.dataset.entityId, priceInput);
        return;
      }
      const edit = event.target?.closest?.('[data-codex-edit]');
      if (edit) {
        event.preventDefault();
        event.stopPropagation();
        context.openDescribe?.({ bucket: edit.getAttribute('data-codex-edit'),
                                 id: edit.getAttribute('data-codex-edit-id'), from: from(state.activeCodexView) });
        return;
      }
      const page = event.target?.closest?.('[data-codex-page-action]');
      if (!page) return;
      event.preventDefault();
      const action = page.getAttribute('data-codex-page-action');
      const view = state.activeCodexView;
      if (action === 'lore-new-world') context.openLore?.({ compose: { scope: 'world' } });
      else if (action === 'lore-new') context.openLore?.({ compose: {} });
      else if (action === 'open-lore') context.openLore?.({});
      else if (action === 'describe-all') context.openDescribe?.({ bucket: VIEW_BUCKETS[view], from: from(view) });
      else if (action === 'edit-trade') context.openDescribe?.({ bucket: 'trade', id: 'trade', from: from(view) });
      else if (action === 'trade-routes') context.openTradeRoutes?.();
      else if (action === 'add-hook' || action === 'add-faith') {
        // This click opens the Lore editor. Its outside click handler would close it.
        event.stopPropagation();
        if (action === 'add-hook') context.openLoreEditor?.('le-hook-title', page);
        else context.addFaith?.(page);
      }
    }

    function init(host) {
      if (initialized) return controller;
      initialized = true;
      listen(host, 'click', onClick);
      return controller;
    }

    function dispose() {
      while (ownedListeners.length) {
        const row = ownedListeners.pop();
        row.target.removeEventListener?.(row.type, row.handler);
      }
      initialized = false;
    }

    const controller = Object.freeze({ init, dispose, decorate });
    return controller;
  }

  return { create, provenance, entriesFor, normalise, VIEW_BUCKETS, PAGE_ACTIONS, PROVENANCE };
}));
