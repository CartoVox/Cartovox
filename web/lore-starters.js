/* Start from a template, and Add several (world/lore_starters.py).

   Your lore offers two sets of first pages seeded from the world -- a
   writer's bible and a GM's world book -- and a box that makes a page for
   each name in a list. Both show every page first: the author unticks what
   they do not want, and a page the Compendium already has is shown as
   already there and is never made again. A make from a preview the world or
   vault has since outgrown answers 409; the preview is read again and the
   author looks once more. The panel keeps its own state across the
   catalog's redraws and draws itself into whatever the catalog gives it. */
(function attachAtlasLoreStarters(root, factory) {
  'use strict';
  const api = Object.freeze(factory());
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  if (root) root.AtlasLoreStarters = api;
}(typeof globalThis !== 'undefined' ? globalThis : this, function loreStartersModule() {
  'use strict';
  // Interface text in the reader's language (web/interface-language.js).
  const t = (key, values = {}) => globalThis.AtlasInterfaceLanguage?.t?.(key, values)
    ?? String(key).replace(/\{(\w+)\}/g, (match, name) => (name in values ? String(values[name]) : match));

  const SETS = Object.freeze([
    ['writers_bible', 'Writer’s bible', 'Three main characters at home in real towns, a page for each era of the world’s history, and a themes page.'],
    ['gm_world_book', 'GM’s world book', 'A faction for each of the first realms, with their friends and enemies, a page of rumours and a page of secrets.'],
  ]);
  const KINDS = Object.freeze([
    ['character', 'Characters'], ['place', 'Places'], ['faction', 'Factions'], ['creature', 'Creatures'],
    ['item', 'Items'], ['event', 'Events'], ['faith', 'Faiths'], ['note', 'Notes'],
  ]);
  const KIND_LABELS = Object.freeze({ character: 'Character page', place: 'Place', faction: 'Faction',
    creature: 'Creature', item: 'Item', event: 'Event', faith: 'Faith', era: 'Era of history', note: 'Note' });

  /* The plan's pages that can still be made, ticked unless left out. */
  function makeable(plan, chosen) {
    return (plan?.items || []).filter(row => !row.exists && chosen.has(row.key));
  }

  function create(context = {}) {
    const doc = context.document || {};
    const state = context.state || {};
    const request = context.fetch;
    // mode: '' (closed), 'sets' or 'several'; plan: the preview shown.
    let mode = '', plan = null, chosen = new Set(), names = '', kind = 'character', busy = false, message = '';
    let world = null, ask = null;

    const el = (tag, text, attrs = {}) => {
      const node = doc.createElement(tag);
      if (text !== null && text !== undefined) node.textContent = text;
      for (const [key, value] of Object.entries(attrs)) {
        if (value !== undefined && value !== null && value !== false) node.setAttribute(key, value === true ? '' : value);
      }
      return node;
    };
    // The catalog redraws the whole page, which drops the focus. A control
    // is remembered by its id or data-lore-starter-* mark and found again
    // after the redraw; `focus` names where to go instead.
    const OPENERS = { sets: '#lore-catalog-template', several: '#lore-catalog-several' };
    const ITEM_MARKS = ['id', 'data-lore-starter-make', 'data-lore-starter-set', 'data-lore-starter-item', 'data-lore-starter-back'];
    function remember(node) {
      if (!node?.closest?.('#lore-starters, .lore-catalog-bar')) return null;
      return ITEM_MARKS.map(name => [name, node.getAttribute?.(name)]).find(([, value]) => value !== null && value !== undefined) || null;
    }
    function find(mark) {
      if (!mark) return null;
      const [name, value] = mark;
      return [...(doc.querySelectorAll?.(`[${name}]`) || [])].find(node => node.getAttribute(name) === value) || null;
    }
    function redraw(focus = '', from = remember(doc.activeElement)) {
      context.render?.();
      const target = (focus && doc.querySelector?.(focus)) || find(from);
      if (target && !target.disabled && doc.activeElement !== target) target.focus?.({ preventScroll: true });
    }
    // Pages made are said in a notice as well, as the catalog's own saves
    // are: the status line is drawn afresh with the page, too late to be heard.
    const announce = text => context.announce?.('completed', text, '');

    async function api(body, worldId) {
      const response = await request(`/api/worlds/${encodeURIComponent(worldId)}/lore-import`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
      });
      const data = await response.json();
      if (!response.ok) {
        const error = new Error(globalThis.AtlasInterfaceLanguage?.say?.(data.i18n?.error, data.error) ?? data.error);
        error.status = response.status;
        throw error;
      }
      return data;
    }

    // task answers where the focus goes once it is done ('' for back to
    // the control that started it).
    async function run(task) {
      if (busy) return;
      const worldId = state.activeWorldId;
      const from = remember(doc.activeElement);
      let focus = '';
      busy = true;
      redraw('', from);
      try {
        focus = await task(worldId) || '';
      } catch (error) {
        if (state.activeWorldId === worldId) message = error.message;
      } finally {
        busy = false;
        if (state.activeWorldId === worldId) redraw(focus, from);
      }
    }

    function adopt(data, body) {
      plan = data;
      ask = body;
      chosen = new Set(data.items.filter(row => !row.exists).map(row => row.key));
    }

    function preview(body) {
      return run(async worldId => {
        const data = await api(body, worldId);
        if (state.activeWorldId !== worldId) return;
        adopt(data, body);
        const there = data.items.filter(row => row.exists).length;
        message = there ? t('{count} of these are already in your Compendium and stay as they are.', { count: there })
          : t('Nothing is made until you press Make.');
        return '[data-lore-starter-item]:not(:disabled), [data-lore-starter-make]';
      });
    }

    function make() {
      const pages = makeable(plan, chosen);
      if (!pages.length) return null;
      const body = { ...ask, action: ask.action.replace('preview', 'make'), token: plan.token,
                     selected: pages.map(row => row.key) };
      const made = mode || 'sets';
      return run(async worldId => {
        try {
          const result = await api(body, worldId);
          if (state.activeWorldId !== worldId) return;
          mode = '';
          plan = null;
          message = result.kept?.length
            ? t('{count} pages made. Kept your own pages of the same name: {names}.', { count: result.made, names: result.kept.join(', ') })
            : t('{count} pages made. They are yours to change, rename or delete.', { count: result.made });
          context.made?.(result);
          announce(message);
          return OPENERS[made] || '';
        } catch (error) {
          if (error.status !== 409) throw error;
          // The world or the vault moved on since the preview: show it again.
          const data = await api(ask, worldId);
          if (state.activeWorldId !== worldId) return;
          adopt(data, ask);
          message = error.message;
          return '[data-lore-starter-item]:not(:disabled), [data-lore-starter-make]';
        }
      });
    }

    function open(next) {
      if (world !== state.activeWorldId) { world = state.activeWorldId; plan = null; names = ''; }
      mode = mode === next && !plan ? '' : next;
      plan = null;
      message = '';
      // Into the panel just opened, or back to its button when it folds.
      redraw(mode === 'several' ? '#lore-several-names' : mode ? '[data-lore-starter-set]' : OPENERS[next]);
    }

    function previewList(box) {
      const list = el('ul', null, { class: 'lore-starter-items', 'aria-label': t('Pages to make') });
      for (const row of plan.items) {
        const item = el('li', null, { class: row.exists ? 'is-there' : '' });
        const label = el('label');
        const check = el('input', null, { type: 'checkbox', 'data-lore-starter-item': row.key,
                                          'aria-label': t('Make {title}', { title: row.title }) });
        check.checked = chosen.has(row.key) && !row.exists;
        check.disabled = busy || row.exists;
        check.addEventListener('change', () => {
          if (check.checked) chosen.add(row.key); else chosen.delete(row.key);
          const count = makeable(plan, chosen).length;
          const button = box.querySelector?.('[data-lore-starter-make]');
          if (button) { button.disabled = busy || !count; button.textContent = t('Make {count} pages', { count }); }
        });
        label.append(check, el('strong', row.title));
        item.append(label, el('small', [t(KIND_LABELS[row.kind] || 'Note'), row.about,
          row.exists ? t('already in your Compendium') : ''].filter(Boolean).join(' · ')));
        list.append(item);
      }
      const count = makeable(plan, chosen).length;
      const makeButton = el('button', t('Make {count} pages', { count }), { type: 'button', class: 'btn btn-primary btn-sm',
                                                                           'data-lore-starter-make': '' });
      makeButton.disabled = busy || !count;
      makeButton.addEventListener('click', make);
      const back = el('button', t('Back'), { type: 'button', class: 'btn btn-ghost btn-sm', 'data-lore-starter-back': '' });
      back.disabled = busy;
      back.addEventListener('click', () => {
        plan = null;
        message = '';
        redraw(mode === 'several' ? '#lore-several-preview' : '[data-lore-starter-set]');
      });
      const row = el('div', null, { class: 'btn-row' });
      row.append(makeButton, back);
      box.append(list, row);
    }

    function setsChooser(box) {
      const list = el('div', null, { class: 'lore-starter-sets' });
      for (const [id, title, blurb] of SETS) {
        const card = el('article', null, { class: 'lore-starter-set' });
        const go = el('button', t('Preview its pages'), { type: 'button', class: 'btn btn-ghost btn-sm',
                                                          'data-lore-starter-set': id,
                                                          'aria-label': t('Preview the pages of the {name}', { name: t(title) }) });
        go.disabled = busy;
        go.addEventListener('click', () => preview({ action: 'set-preview', set: id }));
        card.append(el('strong', t(title)), el('p', t(blurb)), go);
        list.append(card);
      }
      box.append(list);
    }

    function severalForm(box) {
      const text = el('textarea', null, { rows: '6', id: 'lore-several-names', 'aria-label': t('Names, one on each line'),
                                          placeholder: t('One name on each line') });
      text.value = names;
      text.addEventListener('input', () => { names = text.value; });
      const pick = el('select', null, { 'aria-label': t('What kind of page to make'), id: 'lore-several-kind' });
      for (const [value, label] of KINDS) pick.append(el('option', t(label), { value }));
      pick.value = kind;
      pick.addEventListener('change', () => { kind = pick.value; });
      const field = (label, control) => {
        const wrap = el('label', null, { class: 'lore-catalog-field' });
        wrap.append(el('span', label), control);
        return wrap;
      };
      const go = el('button', t('Preview the pages'), { type: 'button', class: 'btn btn-primary btn-sm',
                                                        id: 'lore-several-preview' });
      go.disabled = busy;
      go.addEventListener('click', () => preview({ action: 'several-preview', names: text.value, kind: pick.value }));
      box.append(field(t('Names'), text), field(t('Kind'), pick),
                 el('p', t('Characters become character pages; anything else a page of that kind in Your lore.'), { class: 'side-note' }),
                 go);
    }

    /** The panel for the catalog to place, or null when it is closed. */
    function element({ offer = false } = {}) {
      if (world !== state.activeWorldId) { world = state.activeWorldId; mode = ''; plan = null; names = ''; message = ''; }
      const showing = mode || (offer ? 'sets' : '');
      if (!showing && !message) return null;
      const box = el('section', null, { class: 'lore-starters', id: 'lore-starters',
                                        'aria-label': showing === 'several' ? t('Add several') : t('Start from a template') });
      if (showing) {
        box.append(el('h2', showing === 'several' ? t('Add several') : t('Start from a template')));
        if (!plan && showing === 'sets') {
          box.append(el('p', t('First pages for your Compendium, seeded from this world and linked to its real names.'),
                        { class: 'side-note' }));
        }
      }
      if (message) box.append(el('p', message, { role: 'status', 'aria-live': 'polite', id: 'lore-starters-status' }));
      if (plan) previewList(box);
      else if (showing === 'sets') setsChooser(box);
      else if (showing === 'several') severalForm(box);
      if (mode) {
        const close = el('button', '×', { type: 'button', class: 'icon-btn lore-starters-close', 'data-panel-close': '',
                                          'aria-label': showing === 'several' ? t('Close Add several') : t('Close Start from a template') });
        close.addEventListener('click', () => {
          const opener = OPENERS[mode];
          mode = '';
          plan = null;
          message = '';
          redraw(opener);
        });
        box.prepend(close);
      }
      return box;
    }

    return Object.freeze({ element, open, isOpen: () => Boolean(mode) });
  }

  return { create, makeable, SETS, KINDS };
}));
